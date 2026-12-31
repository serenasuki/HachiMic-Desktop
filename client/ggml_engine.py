"""GGML / GGUF speech backend for HachiMic Desktop Client (Vulkan GPU & fast GGML CPU).

Wraps the portable `qwentts.cpp` binaries (`tools/qwentts-ggml/qwen-tts.exe` &
`qwen-codec.exe`) using Qwen3-TTS-12Hz-0.6B-Base Q8_0 GGUF weights.
- Supports AMD / Intel / NVIDIA GPUs via Vulkan (`device="vulkan"`)
- Supports fast quantized CPU inference (`device="ggml-cpu"`)
- Zero PyTorch dependency; caches per-voice speaker/RVQ latents for fast repeated takes
- Streams 24 kHz 16-bit mono PCM directly into HachiMic's Renders pipeline with instant cancel
"""
import ctypes
import hashlib
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
GGML_BIN_DIR = BASE_DIR / "tools" / "qwentts-ggml"
TALKER_FILE = "qwen-talker-0.6b-base-Q8_0.gguf"
CODEC_FILE = "qwen-tokenizer-12hz-Q8_0.gguf"


def _win_short_path(path: Path) -> str:
    """Return an ASCII-safe Windows 8.3 short path when `path` contains non-ASCII chars.

    The C++ `qwen-tts.exe` binary uses standard `fopen()`, which fails on UTF-8 paths
    outside the active ANSI code page on Windows.
    """
    raw = str(path.resolve())
    if sys.platform != "win32" or raw.isascii():
        return raw
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(raw, buf, len(buf))
        if 0 < n < len(buf) and buf.value.isascii():
            return buf.value
    except Exception:
        pass
    return raw


def _ascii_cache_root(voice_home: Path) -> Path:
    """Pick an ASCII-safe cache directory for temporary reference WAV / .spk / .rvq files."""
    preferred = voice_home / "cache" / "ggml-voices"
    preferred.mkdir(parents=True, exist_ok=True)
    if _win_short_path(preferred).isascii():
        return preferred
    fallback = Path(tempfile.gettempdir()) / "hachimic-ggml-voices"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def locate_ggml_binaries() -> tuple[Path, Path]:
    from studio.settings import StudioError
    tts_exe = GGML_BIN_DIR / "qwen-tts.exe"
    codec_exe = GGML_BIN_DIR / "qwen-codec.exe"
    if not tts_exe.is_file():
        raise StudioError("未检测到 GGML/Vulkan 推理引擎，请点击顶部「✦ 硬件体检」一键补装。")
    return tts_exe, codec_exe


def locate_gguf_files(folder: Path) -> tuple[Path, Path]:
    from studio.settings import StudioError
    root = Path(folder)
    talker = root / TALKER_FILE
    codec = root / CODEC_FILE
    if not talker.is_file() or not codec.is_file():
        raise StudioError("GGUF Q8 量化模型文件不完整，请点击「✦ 硬件体检」一键补全。")
    return talker, codec


class GgmlSpeech:
    """HachiMic-compatible Speech engine backed by qwentts.cpp (Vulkan or GGML CPU)."""

    def __init__(self, folder, device: str):
        from studio.settings import HOME, StudioError
        if not folder:
            raise StudioError("请先安装 GGML/Vulkan 配音模型。")
        self.folder = Path(folder)
        self.device = device  # "vulkan" | "ggml-cpu"
        self.tts_exe, self.codec_exe = locate_ggml_binaries()
        self.talker, self.codec = locate_gguf_files(self.folder)
        self.cache_root = _ascii_cache_root(HOME)
        self.current = None
        self.cuda_graph = "off"
        self.main_graph = "off"
        self.preview = None
        self._vulkan_backend = self._choose_vulkan_backend() if device == "vulkan" else "CPU"
        logging.info(
            "GgmlSpeech ready: device=%s backend=%s talker=%s",
            self.device, self._vulkan_backend, self.talker.name,
        )

    @staticmethod
    def _choose_vulkan_backend() -> str:
        try:
            from client import hardware_check as hw
            vk = hw._detect_vulkan()
            devs = vk.get("devices") or []
            if devs:
                # Prefer discrete GPU first (already sorted by _detect_vulkan), use its ggml index
                return f"Vulkan{devs[0]['index']}"
        except Exception:
            pass
        return ""

    def _build_env(self) -> dict:
        env = os.environ.copy()
        if self.device == "ggml-cpu":
            env["GGML_BACKEND"] = "CPU"
        elif self._vulkan_backend:
            env["GGML_BACKEND"] = self._vulkan_backend
        else:
            env.pop("GGML_BACKEND", None)
        return env

    def _subprocess_kwargs(self, env: dict) -> dict:
        kw = {"env": env, "cwd": str(GGML_BIN_DIR)}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return kw

    def forget(self):
        # Subprocess mode holds zero persistent VRAM/RAM between takes.
        self.current = None
        return

    def _ensure_voice_latents(self, profile, cancel=None) -> tuple[Path | None, Path | None, Path, Path]:
        """Cache pre-encoded .spk + .rvq latents per voice reference for faster repeated synthesis."""
        from studio import audio

        digest = hashlib.sha256(profile.pcm + b"\0" + (profile.text or "").encode("utf-8")).hexdigest()[:20]
        vdir = self.cache_root / digest
        vdir.mkdir(parents=True, exist_ok=True)

        ref_wav = vdir / "ref.wav"
        ref_txt = vdir / "ref.txt"
        ref_spk = vdir / "ref.spk"
        ref_rvq = vdir / "ref.rvq"

        if not ref_wav.is_file():
            ref_wav.write_bytes(audio.wav(profile.pcm))
        clean_ref_text = " ".join((profile.text or "").splitlines()).strip()
        if not ref_txt.is_file() or ref_txt.read_text(encoding="utf-8", errors="ignore") != clean_ref_text:
            ref_txt.write_text(clean_ref_text, encoding="utf-8")

        if ref_spk.is_file() and ref_rvq.is_file() and ref_spk.stat().st_size > 0 and ref_rvq.stat().st_size > 0:
            return ref_spk, ref_rvq, ref_wav, ref_txt

        if not self.codec_exe.is_file():
            return None, None, ref_wav, ref_txt

        if cancel is not None and cancel.is_set():
            raise InterruptedError

        cmd = [
            str(self.codec_exe),
            "--model", _win_short_path(self.codec),
            "--talker", _win_short_path(self.talker),
            "-i", _win_short_path(ref_wav),
        ]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                timeout=90,
                **self._subprocess_kwargs(self._build_env()),
            )
            if res.returncode == 0 and ref_spk.is_file() and ref_rvq.is_file():
                return ref_spk, ref_rvq, ref_wav, ref_txt
            logging.warning("qwen-codec pre-encode fallback (rc=%s)", res.returncode)
        except Exception as exc:
            logging.warning("qwen-codec pre-encode error (%s); falling back to --ref-wav", type(exc).__name__)
        return None, None, ref_wav, ref_txt

    def stream(self, text, profile, seed, cancel=None):
        from studio.settings import StudioError

        if cancel is not None and cancel.is_set():
            raise InterruptedError

        ref_spk, ref_rvq, ref_wav, ref_txt = self._ensure_voice_latents(profile, cancel=cancel)
        if cancel is not None and cancel.is_set():
            raise InterruptedError

        clean_text = " ".join(str(text or "").splitlines()).strip()
        if not clean_text:
            raise StudioError("请输入要配音的文字。")

        max_new = min(768, max(64, 54 + len(clean_text) * 8))
        cmd = [
            str(self.tts_exe),
            "--model", _win_short_path(self.talker),
            "--codec", _win_short_path(self.codec),
            "--lang", "Chinese",
            "--seed", str(int(seed) & 0x7FFFFFFF),
            "--max-new", str(max_new),
            "-o", "-",
        ]
        if ref_spk is not None and ref_rvq is not None:
            cmd += ["--ref-spk", _win_short_path(ref_spk), "--ref-rvq", _win_short_path(ref_rvq)]
        else:
            cmd += ["--ref-wav", _win_short_path(ref_wav)]
        if ref_txt.is_file() and ref_txt.stat().st_size > 0:
            cmd += ["--ref-text", _win_short_path(ref_txt)]

        err_fd, err_path = tempfile.mkstemp(prefix="hachimic_ggml_", suffix=".log")
        os.close(err_fd)
        proc = None
        stop_watch = threading.Event()
        cancelled = False

        try:
            with open(err_path, "wb") as err_file:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=err_file,
                    **self._subprocess_kwargs(self._build_env()),
                )

                def watch_cancel():
                    nonlocal cancelled
                    while not stop_watch.is_set():
                        if cancel is not None and cancel.is_set():
                            cancelled = True
                            try:
                                proc.kill()
                            except OSError:
                                pass
                            return
                        stop_watch.wait(0.12)

                watcher = threading.Thread(target=watch_cancel, daemon=True)
                watcher.start()

                assert proc.stdin is not None and proc.stdout is not None
                try:
                    proc.stdin.write(clean_text.encode("utf-8"))
                    proc.stdin.close()
                except OSError:
                    pass

                # Strip the 44-byte streaming RIFF/WAV header, then yield aligned s16le 24kHz PCM chunks.
                header = bytearray()
                while len(header) < 44:
                    part = proc.stdout.read(44 - len(header))
                    if not part:
                        break
                    header.extend(part)

                total_pcm = 0
                leftover = b""
                if len(header) == 44 and header[:4] == b"RIFF":
                    while True:
                        if cancel is not None and cancel.is_set():
                            cancelled = True
                            try:
                                proc.kill()
                            except OSError:
                                pass
                            raise InterruptedError
                        raw = proc.stdout.read(16384)
                        if not raw:
                            break
                        buf = leftover + raw
                        if len(buf) % 2:
                            leftover = buf[-1:]
                            buf = buf[:-1]
                        else:
                            leftover = b""
                        if buf:
                            total_pcm += len(buf)
                            yield buf

                rc = proc.wait(timeout=15)
                stop_watch.set()
                watcher.join(timeout=1.0)

            if cancelled or (cancel is not None and cancel.is_set()):
                raise InterruptedError

            if rc != 0 or total_pcm < 4800:
                err_tail = ""
                try:
                    err_tail = Path(err_path).read_text(encoding="utf-8", errors="replace")[-600:]
                except OSError:
                    pass
                logging.error("qwen-tts.exe failed (device=%s rc=%s bytes=%s): %s", self.device, rc, total_pcm, err_tail)
                if self.device == "vulkan":
                    raise StudioError(
                        "Vulkan 显卡推理失败，请更新 AMD/Intel/NVIDIA 显卡驱动，或在「✦ 硬件体检」里切换到「轻薄本极速版（GGML CPU）」。"
                    )
                raise StudioError("GGML 量化引擎合成失败，请检查模型文件是否完整或重试。")
        finally:
            stop_watch.set()
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:
                    pass
            try:
                Path(err_path).unlink(missing_ok=True)
            except OSError:
                pass
            if profile.temporary:
                try:
                    digest = hashlib.sha256(profile.pcm + b"\0" + (profile.text or "").encode("utf-8")).hexdigest()[:20]
                    shutil.rmtree(self.cache_root / digest, ignore_errors=True)
                except OSError:
                    pass

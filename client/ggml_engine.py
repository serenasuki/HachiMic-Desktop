"""GGML / GGUF speech backend for HachiMic Desktop Client (Vulkan GPU & fast GGML CPU).

Uses persistent hot-loaded `tts-server.exe` from ServeurpersoCom/qwentts.cpp:
- Loads Talker + 12Hz Tokenizer GGUF ONCE into VRAM/RAM (0 ms reload across takes & segments!)
- Automatically unloads after 5 minutes of inactivity to return 100% VRAM/RAM
- Pre-encodes voice references on CPU F32 (`qwen-codec.exe --device CPU`) to prevent FP16
  encoder quantization noise / metallic artifacts, and registers latents via POST /v1/audio/voices
- Streams 24 kHz 16-bit mono PCM via POST /v1/audio/speech with per-request seed & instant cancel
- Enables `--clamp-fp16` on Vulkan GPUs to guard against L27 outlier FP16 overflow on AMD/Intel/NVIDIA
- Gracefully falls back to `qwen-tts.exe` subprocess mode if an older binary lacks /v1/audio/voices
"""
import atexit
import base64
import ctypes
import hashlib
import http.client
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
GGML_BIN_DIR = BASE_DIR / "tools" / "qwentts-ggml"
TALKER_FILE = "qwen-talker-0.6b-base-Q8_0.gguf"
CODEC_FILE = "qwen-tokenizer-12hz-Q8_0.gguf"
IDLE_UNLOAD_SECONDS = 300  # auto-release VRAM after 5 minutes idle

_ACTIVE_ENGINES: list["GgmlSpeech"] = []
_ACTIVE_LOCK = threading.Lock()


def shutdown_all_ggml_servers():
    with _ACTIVE_LOCK:
        engines = list(_ACTIVE_ENGINES)
    for eng in engines:
        try:
            eng.shutdown()
        except Exception:
            pass


atexit.register(shutdown_all_ggml_servers)


def _win_short_path(path: Path) -> str:
    """Return an ASCII-safe Windows 8.3 short path when `path` contains non-ASCII chars."""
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
    preferred = voice_home / "cache" / "ggml-voices-v2"
    preferred.mkdir(parents=True, exist_ok=True)
    if _win_short_path(preferred).isascii():
        return preferred
    fallback = Path(tempfile.gettempdir()) / "hachimic-ggml-voices-v2"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def locate_ggml_binaries() -> tuple[Path, Path, Path]:
    from studio.settings import StudioError
    server_exe = GGML_BIN_DIR / "tts-server.exe"
    tts_exe = GGML_BIN_DIR / "qwen-tts.exe"
    codec_exe = GGML_BIN_DIR / "qwen-codec.exe"
    if not server_exe.is_file() and not tts_exe.is_file():
        raise StudioError("未检测到 GGML/Vulkan 推理引擎，请点击顶部「✦ 硬件体检」一键补装。")
    return server_exe, tts_exe, codec_exe


def locate_gguf_files(folder: Path) -> tuple[Path, Path]:
    from studio.settings import StudioError
    root = Path(folder)
    talker = root / TALKER_FILE
    codec = root / CODEC_FILE
    if not talker.is_file() or not codec.is_file():
        raise StudioError("GGUF Q8 量化模型文件不完整，请点击「✦ 硬件体检」一键补全。")
    return talker, codec


def _supports_flag(exe: Path, flag: str) -> bool:
    try:
        kw = {"capture_output": True, "timeout": 5, "cwd": str(GGML_BIN_DIR)}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        r = subprocess.run([str(exe), "--help"], **kw)
        out = (r.stdout or b"") + (r.stderr or b"")
        return flag.encode("ascii") in out
    except Exception:
        return False


class GgmlSpeech:
    """HachiMic-compatible Speech engine backed by persistent qwentts.cpp `tts-server.exe`."""

    def __init__(self, folder, device: str):
        from studio.settings import HOME, StudioError
        if not folder:
            raise StudioError("请先安装 GGML/Vulkan 配音模型。")
        self.folder = Path(folder)
        self.device = device  # "vulkan" | "ggml-cpu"
        self.server_exe, self.tts_exe, self.codec_exe = locate_ggml_binaries()
        self.talker, self.codec = locate_gguf_files(self.folder)
        self.cache_root = _ascii_cache_root(HOME)
        self.current = None
        self.cuda_graph = "off"
        self.main_graph = "off"
        self.preview = None

        self._backend_name = self._choose_vulkan_backend() if device == "vulkan" else "CPU"
        self._has_device_flag = self.server_exe.is_file() and _supports_flag(self.server_exe, "--device")
        self._codec_has_device_flag = self.codec_exe.is_file() and _supports_flag(self.codec_exe, "--device")
        self._use_persistent_server = self._has_device_flag  # New ServeurpersoCom/qwentts.cpp supports --device & /v1/audio/voices

        self._srv_lock = threading.Lock()
        self._srv_proc: subprocess.Popen | None = None
        self._srv_port: int = 0
        self._srv_log_path: str = ""
        self._registered_voices: set[str] = set()
        self._last_used: float = 0.0
        self._busy_count: int = 0
        self._stop_reaper = threading.Event()

        with _ACTIVE_LOCK:
            _ACTIVE_ENGINES.append(self)

        if self._use_persistent_server:
            threading.Thread(target=self._idle_reaper, daemon=True, name="ggml-idle-reaper").start()

        logging.info(
            "GgmlSpeech ready: device=%s backend=%s persistent=%s talker=%s",
            self.device, self._backend_name, self._use_persistent_server, self.talker.name,
        )

    @staticmethod
    def _choose_vulkan_backend() -> str:
        try:
            from client import hardware_check as hw
            vk = hw._detect_vulkan()
            devs = vk.get("devices") or []
            if devs:
                return f"Vulkan{devs[0]['index']}"
        except Exception:
            pass
        return "Vulkan0"

    def _subprocess_kwargs(self, env: dict | None = None) -> dict:
        kw = {"env": env or os.environ.copy(), "cwd": str(GGML_BIN_DIR)}
        if sys.platform == "win32":
            kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return kw

    def _build_env(self, force_cpu: bool = False) -> dict:
        env = os.environ.copy()
        if force_cpu or self.device == "ggml-cpu":
            env["GGML_BACKEND"] = "CPU"
        elif self._backend_name:
            env["GGML_BACKEND"] = self._backend_name
        else:
            env.pop("GGML_BACKEND", None)
        return env

    def _idle_reaper(self):
        while not self._stop_reaper.wait(20.0):
            with self._srv_lock:
                if (
                    self._srv_proc is not None
                    and self._busy_count == 0
                    and self._last_used > 0
                    and (time.monotonic() - self._last_used) >= IDLE_UNLOAD_SECONDS
                ):
                    logging.info("GgmlSpeech idle for %ss; unloading persistent tts-server to free VRAM/RAM.", IDLE_UNLOAD_SECONDS)
                    self._stop_server_locked()

    def _stop_server_locked(self):
        proc, self._srv_proc = self._srv_proc, None
        self._srv_port = 0
        self._registered_voices.clear()
        log_path, self._srv_log_path = self._srv_log_path, ""
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=4)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    pass
        if log_path:
            try:
                Path(log_path).unlink(missing_ok=True)
            except OSError:
                pass

    def shutdown(self):
        self._stop_reaper.set()
        with self._srv_lock:
            self._stop_server_locked()

    def forget(self):
        self.current = None
        with self._srv_lock:
            if self._busy_count == 0:
                self._stop_server_locked()

    def _http_json(self, method: str, path: str, payload: dict | None = None, timeout: float = 30.0) -> tuple[int, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self._srv_port, timeout=timeout)
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
            headers = {"Content-Type": "application/json", "Connection": "close"} if body is not None else {"Connection": "close"}
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            try:
                data = json.loads(raw.decode("utf-8", errors="replace")) if raw else {}
            except ValueError:
                data = {"raw": raw.decode("utf-8", errors="replace")[:300]}
            return resp.status, data
        finally:
            conn.close()

    def _ensure_server(self) -> int:
        from studio.settings import StudioError

        with self._srv_lock:
            if self._srv_proc is not None and self._srv_proc.poll() is None and self._srv_port:
                try:
                    status, _ = self._http_json("GET", "/health", timeout=2.0)
                    if status == 200:
                        return self._srv_port
                except Exception:
                    pass
                self._stop_server_locked()

            port = _pick_free_port()
            fd, log_path = tempfile.mkstemp(prefix="hachimic_ggml_srv_", suffix=".log")
            os.close(fd)
            cmd = [
                str(self.server_exe),
                "--model", _win_short_path(self.talker),
                "--codec", _win_short_path(self.codec),
                "--device", self._backend_name,
                "--host", "127.0.0.1",
                "--port", str(port),
                "--lang", "Chinese",
            ]
            if self.device == "vulkan":
                cmd.append("--clamp-fp16")

            log_fh = open(log_path, "wb")
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    **self._subprocess_kwargs(self._build_env()),
                )
            except Exception as exc:
                log_fh.close()
                Path(log_path).unlink(missing_ok=True)
                raise StudioError(f"无法启动 GGML 推理服务：{exc}") from exc
            log_fh.close()

            self._srv_proc = proc
            self._srv_port = port
            self._srv_log_path = log_path
            self._registered_voices.clear()

            deadline = time.monotonic() + 60.0
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    tail = ""
                    try:
                        tail = Path(log_path).read_text(encoding="utf-8", errors="replace")[-600:]
                    except OSError:
                        pass
                    self._stop_server_locked()
                    logging.error("tts-server exited early (rc=%s): %s", proc.returncode, tail)
                    if self.device == "vulkan":
                        raise StudioError(
                            "Vulkan 显卡推理服务启动失败，请更新显卡驱动，或在「✦ 硬件体检」里切换到「轻薄本极速版（GGML CPU）」。"
                        )
                    raise StudioError("GGML 量化推理服务启动失败，请核对模型文件是否完整。")
                try:
                    status, _ = self._http_json("GET", "/health", timeout=1.5)
                    if status == 200:
                        self._last_used = time.monotonic()
                        logging.info("Persistent tts-server ready on 127.0.0.1:%s (%s)", port, self._backend_name)
                        return port
                except Exception:
                    pass
                time.sleep(0.15)

            self._stop_server_locked()
            raise StudioError("GGML 推理服务启动超时，请检查内存/显存空间后重试。")

    def _ensure_voice_latents(self, profile, cancel=None) -> tuple[str, Path | None, Path | None, Path, Path]:
        """Pre-encode reference WAV on CPU F32 to avoid FP16 codec encoder distortion."""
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
            return digest, ref_spk, ref_rvq, ref_wav, ref_txt

        if not self.codec_exe.is_file():
            return digest, None, None, ref_wav, ref_txt

        if cancel is not None and cancel.is_set():
            raise InterruptedError

        # Always encode reference latents on CPU F32 so FP16 GPU rounding never contaminates cached .rvq/.spk.
        cmd = [
            str(self.codec_exe),
            "--model", _win_short_path(self.codec),
            "--talker", _win_short_path(self.talker),
            "-i", _win_short_path(ref_wav),
        ]
        if self._codec_has_device_flag:
            cmd += ["--device", "CPU"]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                timeout=90,
                **self._subprocess_kwargs(self._build_env(force_cpu=True)),
            )
            if res.returncode == 0 and ref_spk.is_file() and ref_rvq.is_file():
                return digest, ref_spk, ref_rvq, ref_wav, ref_txt
            logging.warning("qwen-codec CPU pre-encode fallback (rc=%s)", res.returncode)
        except Exception as exc:
            logging.warning("qwen-codec CPU pre-encode error (%s); falling back", type(exc).__name__)
        return digest, None, None, ref_wav, ref_txt

    def _register_voice_on_server(self, voice_name: str, ref_spk: Path | None, ref_rvq: Path | None,
                                  ref_wav: Path, ref_text: str):
        from studio.settings import StudioError

        with self._srv_lock:
            if voice_name in self._registered_voices:
                return
        payload = {"name": voice_name, "ref_text": ref_text}
        if ref_spk is not None and ref_rvq is not None:
            payload["spk_b64"] = base64.b64encode(ref_spk.read_bytes()).decode("ascii")
            payload["rvq_b64"] = base64.b64encode(ref_rvq.read_bytes()).decode("ascii")
        else:
            payload["wav_b64"] = base64.b64encode(ref_wav.read_bytes()).decode("ascii")
        status, resp = self._http_json("POST", "/v1/audio/voices", payload, timeout=60.0)
        if status not in (200, 201):
            raise StudioError(f"注册音色特征失败（HTTP {status}）：{resp}")
        with self._srv_lock:
            self._registered_voices.add(voice_name)

    def _stream_via_server(self, clean_text: str, profile, seed: int, max_new: int, cancel=None):
        from studio.settings import StudioError

        digest, ref_spk, ref_rvq, ref_wav, ref_txt = self._ensure_voice_latents(profile, cancel=cancel)
        clean_ref_text = ref_txt.read_text(encoding="utf-8", errors="ignore").strip() if ref_txt.is_file() else ""
        if cancel is not None and cancel.is_set():
            raise InterruptedError

        port = self._ensure_server()
        with self._srv_lock:
            self._busy_count += 1
        conn = None
        stop_watch = threading.Event()
        cancelled = False
        try:
            self._register_voice_on_server(digest, ref_spk, ref_rvq, ref_wav, clean_ref_text)
            if cancel is not None and cancel.is_set():
                raise InterruptedError

            body = json.dumps({
                "input": clean_text,
                "voice": digest,
                "language": "Chinese",
                "response_format": "pcm",
                "seed": int(seed) & 0x7FFFFFFF,
                "max_new_tokens": max_new,
            }, ensure_ascii=False).encode("utf-8")

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=180)
            conn.request("POST", "/v1/audio/speech", body=body, headers={
                "Content-Type": "application/json",
                "Connection": "close",
            })

            def watch_cancel():
                nonlocal cancelled
                while not stop_watch.is_set():
                    if cancel is not None and cancel.is_set():
                        cancelled = True
                        try:
                            conn.close()
                        except Exception:
                            pass
                        return
                    stop_watch.wait(0.12)

            watcher = threading.Thread(target=watch_cancel, daemon=True)
            watcher.start()

            try:
                resp = conn.getresponse()
            except Exception as exc:
                if cancelled or (cancel is not None and cancel.is_set()):
                    raise InterruptedError from None
                raise StudioError(f"GGML 推理服务连接中断：{type(exc).__name__}") from exc

            if resp.status != 200:
                err_txt = resp.read().decode("utf-8", errors="replace")[:300]
                raise StudioError(f"GGML 合成请求失败（HTTP {resp.status}）：{err_txt}")

            total_pcm = 0
            leftover = b""
            while True:
                if cancel is not None and cancel.is_set():
                    cancelled = True
                    raise InterruptedError
                try:
                    raw = resp.read(16384)
                except Exception:
                    if cancelled or (cancel is not None and cancel.is_set()):
                        raise InterruptedError from None
                    raise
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

            if cancelled or (cancel is not None and cancel.is_set()):
                raise InterruptedError
            if total_pcm < 4800:
                raise StudioError("GGML 量化引擎未返回有效音频，请重试。")
            self.current = profile.key
        finally:
            stop_watch.set()
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            with self._srv_lock:
                self._busy_count = max(0, self._busy_count - 1)
                self._last_used = time.monotonic()
            if profile.temporary:
                try:
                    self._http_json("DELETE", f"/v1/audio/voices/{digest}", timeout=3.0)
                    with self._srv_lock:
                        self._registered_voices.discard(digest)
                except Exception:
                    pass
                shutil.rmtree(self.cache_root / digest, ignore_errors=True)

    def _stream_via_cli(self, clean_text: str, profile, seed: int, max_new: int, cancel=None):
        """Legacy fallback when running an older qwen-tts.exe without persistent voice API."""
        from studio.settings import StudioError

        digest, ref_spk, ref_rvq, ref_wav, ref_txt = self._ensure_voice_latents(profile, cancel=cancel)
        if cancel is not None and cancel.is_set():
            raise InterruptedError

        cmd = [
            str(self.tts_exe),
            "--model", _win_short_path(self.talker),
            "--codec", _win_short_path(self.codec),
            "--lang", "Chinese",
            "--seed", str(int(seed) & 0x7FFFFFFF),
            "--max-new", str(max_new),
            "-o", "-",
        ]
        if self.device == "vulkan":
            cmd.append("--clamp-fp16")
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
                shutil.rmtree(self.cache_root / digest, ignore_errors=True)

    def stream(self, text, profile, seed, cancel=None):
        from studio.settings import StudioError

        if cancel is not None and cancel.is_set():
            raise InterruptedError
        clean_text = " ".join(str(text or "").splitlines()).strip()
        if not clean_text:
            raise StudioError("请输入要配音的文字。")
        max_new = min(768, max(64, 54 + len(clean_text) * 8))
        if self._use_persistent_server:
            yield from self._stream_via_server(clean_text, profile, seed, max_new, cancel=cancel)
        else:
            yield from self._stream_via_cli(clean_text, profile, seed, max_new, cancel=cancel)

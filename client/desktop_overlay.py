"""Non-destructive runtime overlay for HachiMic Desktop Client.

Keeps every desktop enhancement (auto-export directory, Chinese filename sanitization &
anti-overwrite, 3.6 GiB VRAM guard protecting other GPU apps, hardware wizard, one-click
installer, custom theme/mascot injection, and upstream auto-updater APIs) working
seamlessly even after `HachiMic/` is updated to any newer upstream version from
https://github.com/Hajimi0721owo/HachiMic.
"""
import base64
import hmac
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
DEFAULT_HOME_MARKER = os.path.normcase(os.path.join("hachimic-home", "takes"))
CLOSE_ACTIONS = {"ask", "tray", "exit"}
EXPORT_FORMATS = {"wav", "mp3"}


def _find_ffmpeg_exe() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        from client import hardware_check as hw
        ff = hw._detect_ffmpeg()
        if ff.get("installed") and ff.get("path"):
            return str(ff["path"])
    except Exception:
        pass
    return ""


def wav_to_mp3(wav_bytes: bytes) -> bytes:
    """Convert in-memory WAV bytes to high-quality VBR MP3 (~190 kbps) via FFmpeg."""
    from studio.settings import StudioError
    exe = _find_ffmpeg_exe()
    if not exe:
        raise StudioError("导出 MP3 需要 FFmpeg，请先点击「硬件体检」一键补齐环境。")
    kwargs = {"input": wav_bytes, "capture_output": True, "timeout": 60}
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        res = subprocess.run(
            [exe, "-hide_banner", "-loglevel", "error", "-f", "wav", "-i", "pipe:0",
             "-codec:a", "libmp3lame", "-q:a", "2", "-f", "mp3", "pipe:1"],
            **kwargs,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StudioError("MP3 转换失败，请稍后重试。") from exc
    if res.returncode != 0 or not res.stdout:
        raise StudioError("MP3 编码失败，请确认 FFmpeg 可用。")
    return res.stdout


def build_diagnostic_report(studio=None) -> str:
    """Build a privacy-sanitized plaintext diagnostic report for troubleshooting."""
    from client import client_updater, hardware_check as hw, updater
    diag = hw.run_diagnostics(check_network=False)
    upd = updater.GLOBAL_UPDATER.summary()
    cupd = client_updater.CLIENT_UPDATER.summary()
    home_str = str(Path.home())
    base_str = str(hw.BASE_DIR)

    def scrub(text: str) -> str:
        s = str(text or "")
        for raw, repl in ((base_str, "<APP_DIR>"), (home_str, "<USER_HOME>")):
            if raw:
                s = re.sub(re.escape(raw), repl, s, flags=re.IGNORECASE)
        return s

    gpu = diag.get("gpu")
    gpu_line = (
        f"{gpu['name']} ({gpu['vram_total_gb']} GB VRAM, CC {gpu['compute_cap']}, Driver {gpu['driver_version']})"
        if gpu else "无可用 NVIDIA 独显"
    )
    vk_primary = (diag.get("vulkan") or {}).get("primary")
    vk_line = (
        f"{vk_primary['name']} ({vk_primary['vendor']}, {vk_primary['type']}, API {vk_primary['api']})"
        if vk_primary else "未检测到可用 Vulkan GPU"
    )
    env = diag.get("env") or {}
    ggml_rt = diag.get("ggml_runtime") or {}
    lines = [
        "=== HachiMic 桌面客户端诊断报告（已脱敏） ===",
        f"时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"客户端版本: {cupd.get('current_version') or 'unknown'} (最新: {cupd.get('latest_version') or '-'})",
        f"上游核心版本: {upd.get('current_version') or 'unknown'} (通道: {upd.get('channel')}, 提交: {upd.get('current_commit') or '-'})",
        f"操作系统: {diag.get('os', {}).get('label', '')}",
        f"CPU / 内存: {diag.get('cpu_ram', {}).get('name', '')} | {diag.get('cpu_ram', {}).get('physical_cores', '?')} 核 / {diag.get('cpu_ram', {}).get('ram_gb', '?')} GB",
        f"NVIDIA 显卡: {gpu_line}",
        f"Vulkan 显卡: {vk_line}",
        f"磁盘剩余: {diag.get('disk_free_gb', '?')} GB",
        f"推荐方案 / 当前方案: {diag.get('recommended_profile')} / {diag.get('current_profile') or '未配置'} (PyTorch index: {diag.get('pytorch_index')})",
        f"Python 环境: torch={env.get('torch') or '未安装'}, cuda_ready={env.get('cuda_ready')}, qwen_tts={env.get('qwen_tts')}, pywebview={env.get('pywebview')}",
        f"GGML/Vulkan 引擎: {'常驻高速版已就绪' if ggml_rt.get('fast_runtime') else ('旧版已安装（建议升级）' if ggml_rt.get('installed') else '未安装')} (vulkan_dll={bool(ggml_rt.get('vulkan_dll'))})",
        f"运行库: WebView2={diag.get('webview2', {}).get('version') or '缺失'} | VC++={diag.get('vcredist', {}).get('version') or '缺失'} | FFmpeg={'已就绪' if diag.get('ffmpeg', {}).get('installed') else '缺失'}",
        f"模型状态: 0.6B={'就绪' if diag.get('models', {}).get('tts06', {}).get('installed') else '未下载'} | 1.7B={'就绪' if diag.get('models', {}).get('tts', {}).get('installed') else '未下载'} | 0.6B-Q8-GGUF={'就绪' if diag.get('models', {}).get('gguf06', {}).get('installed') else '未下载'}",
    ]
    if studio is not None:
        exp = studio.archive.export_config()
        lines.append(
            f"运行状态: tts={bool(studio.renders.folder)}, engine_loaded={studio.renders.engine is not None}, "
            f"auto_export={exp.get('auto_export')}, format={exp.get('export_format')}, close_action={get_client_prefs()['close_action']}"
        )
    if diag.get("warnings"):
        lines.append("体检警告:")
        for w in diag["warnings"]:
            lines.append(f"  - {scrub(w)}")

    log_file = hw.VOICE_HOME / "logs" / "desktop.log"
    if log_file.is_file():
        try:
            tail = log_file.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]
            if tail:
                lines.append("--- 最近客户端日志（脱敏） ---")
                lines.extend(scrub(row) for row in tail)
        except OSError:
            pass
    return "\n".join(lines)

_INSTALLED = False
_DESKTOP_HOOKS = {"show_window": None, "on_export": None}


def register_desktop_hooks(*, show_window=None, on_export=None):
    if show_window is not None:
        _DESKTOP_HOOKS["show_window"] = show_window
    if on_export is not None:
        _DESKTOP_HOOKS["on_export"] = on_export


def get_client_prefs() -> dict:
    from studio.settings import config
    cfg = config()
    action = cfg.get("close_action")
    if action not in CLOSE_ACTIONS:
        action = "ask"
    try:
        vram = float(cfg.get("vram_limit_gb", 0) or 0)
        if vram < 0 or vram > 128:
            vram = 0.0
    except (TypeError, ValueError):
        vram = 0.0
    return {"close_action": action, "vram_limit_gb": round(vram, 1)}


def set_client_prefs(*, close_action=None, vram_limit_gb=None) -> dict:
    from studio.settings import CONFIG, StudioError, config, save_json
    cfg = config()
    changed = False
    if close_action is not None:
        if close_action not in CLOSE_ACTIONS:
            raise StudioError("无效的关闭行为选项。")
        cfg["close_action"] = close_action
        changed = True
    if vram_limit_gb is not None:
        try:
            val = float(vram_limit_gb)
        except (TypeError, ValueError) as exc:
            raise StudioError("无效的显存上限数值。") from exc
        if val <= 0:
            cfg["vram_limit_gb"] = 0
        else:
            cfg["vram_limit_gb"] = round(max(1.5, min(128.0, val)), 1)
        changed = True
    if changed:
        save_json(CONFIG, cfg)
    return get_client_prefs()


def _safe_cache_targets() -> list[Path]:
    """Only disposable installer/updater caches. NEVER touches venv-qwen, models, voices or takes."""
    from client import hardware_check as hw
    return [
        hw.BASE_DIR / "tools" / "uv-cache",
        hw.VOICE_HOME / "update_staging",
        hw.VOICE_HOME / "rollback_staging",
        hw.VOICE_HOME / "update_download.zip",
        hw.VOICE_HOME / "client_update_staging",
        hw.VOICE_HOME / "client_update_download.zip",
    ]


def _scan_cache() -> tuple[int, int, list[Path], list[Path]]:
    """Inspect disposable cache targets with NTFS hardlink awareness.

    On Windows, `uv` hardlinks installed packages between `tools/uv-cache` and `venv-qwen`.
    Files that still have hardlinks outside the cache take 0 extra disk space and are often
    locked by running DLLs, so only inodes whose links all live inside the cache are genuinely
    reclaimable.

    Returns: (reclaimable_bytes, shared_bytes, reclaimable_files, dir_targets_to_prune)
    """
    reclaimable = 0
    shared = 0
    reclaimable_files: list[Path] = []
    dir_targets: list[Path] = []

    for target in _safe_cache_targets():
        if target.is_file():
            try:
                sz = target.stat().st_size
                reclaimable += sz
                reclaimable_files.append(target)
            except OSError:
                pass
            continue
        if not target.is_dir():
            continue

        dir_targets.append(target)
        is_uv_cache = target.name.lower() == "uv-cache"
        # Map (st_dev, st_ino) -> [size, st_nlink, [paths...]] only for multi-link files
        inodes: dict[tuple[int, int], list] = {}
        stack = [str(target)]
        while stack:
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    for entry in it:
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                stack.append(entry.path)
                                continue
                            if not is_uv_cache:
                                sz = entry.stat(follow_symlinks=False).st_size
                                reclaimable += sz
                                reclaimable_files.append(Path(entry.path))
                                continue
                            st = os.stat(entry.path, follow_symlinks=False)
                            if st.st_nlink <= 1 or not st.st_ino:
                                reclaimable += st.st_size
                                reclaimable_files.append(Path(entry.path))
                            else:
                                key = (st.st_dev, st.st_ino)
                                rec = inodes.get(key)
                                if rec is None:
                                    inodes[key] = [st.st_size, st.st_nlink, [Path(entry.path)]]
                                else:
                                    rec[2].append(Path(entry.path))
                        except OSError:
                            continue
            except OSError:
                continue

        for sz, nlink, paths in inodes.values():
            if len(paths) >= nlink:
                reclaimable += sz
                reclaimable_files.extend(paths)
            else:
                shared += sz

    return reclaimable, shared, reclaimable_files, dir_targets


def _unlink_force(path: Path) -> bool:
    try:
        path.unlink(missing_ok=True)
        return True
    except PermissionError:
        try:
            os.chmod(path, stat.S_IWRITE)
            path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
    except OSError:
        return False


def _prune_empty_dirs(root: Path):
    for dp, _, _ in os.walk(str(root), topdown=False):
        try:
            os.rmdir(dp)
        except OSError:
            pass


def cache_info() -> dict:
    reclaimable, shared, _, _ = _scan_cache()
    return {
        "bytes": reclaimable,
        "mb": round(reclaimable / (1024 * 1024), 1),
        "shared_mb": round(shared / (1024 * 1024), 1),
    }


def clear_install_cache() -> dict:
    before, _, files, dir_targets = _scan_cache()
    locked_count = 0
    for f in files:
        if not _unlink_force(f):
            locked_count += 1
    for d in dir_targets:
        if d.name.lower() != "uv-cache":
            shutil.rmtree(d, ignore_errors=True)
        else:
            _prune_empty_dirs(d)
    after_info = cache_info()
    after = after_info["bytes"]
    freed = max(0, before - after)
    return {
        "freed_bytes": freed,
        "freed_mb": round(freed / (1024 * 1024), 1),
        "remaining_mb": after_info["mb"],
        "shared_mb": after_info["shared_mb"],
        "locked_count": locked_count,
    }


def sanitize_filename_part(value, max_len=18):
    text = re.sub(r'[\r\n\t]+', ' ', str(value or ''))
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]+', '', text)
    text = re.sub(r'\s+', '_', text.strip())
    text = re.sub(r'_+', '_', text)[:max_len].strip(' ._')
    if text.split('.')[0].upper() in WINDOWS_RESERVED:
        text = f"_{text}"
    return text


def unique_path(directory: Path, stem: str, ext: str) -> Path:
    from studio.settings import StudioError
    ext = ext if ext.startswith('.') else f'.{ext}'
    candidate = directory / f"{stem}{ext}"
    idx = 2
    while candidate.exists():
        candidate = directory / f"{stem}_{idx}{ext}"
        idx += 1
        if idx > 9999:
            raise StudioError("目标目录同名文件过多，请更换目录或清理旧文件。")
    return candidate


def write_unique(directory: Path, stem: str, ext: str, data: bytes) -> Path:
    from studio.settings import StudioError
    for _ in range(64):
        candidate = unique_path(directory, stem, ext)
        try:
            with open(candidate, "xb") as handle:
                handle.write(data)
            return candidate
        except FileExistsError:
            continue
    raise StudioError("目标目录同名文件冲突过多，请稍后重试。")


def _patch_archive():
    from studio import archive as hachi_archive
    from studio import audio
    from studio.settings import CONFIG, HOME, StudioError, config, private_dir, save_json

    Archive = hachi_archive.Archive
    if getattr(Archive, "_gemini_overlay", False):
        return

    def _resolve_export_dir(raw_dir):
        default = HOME / "takes"
        if not raw_dir:
            return default, True
        target = Path(raw_dir).expanduser()
        if not target.exists() and os.path.normcase(str(target)).rstrip("\\/").endswith(DEFAULT_HOME_MARKER):
            return default, True
        return target, os.path.normcase(str(target)) == os.path.normcase(str(default))

    def export_config(self):
        cfg = config()
        raw_dir = str(cfg.get("export_dir") or "").strip()
        target, is_default = _resolve_export_dir(raw_dir)
        auto_export = cfg.get("auto_export", True) is not False
        fmt = str(cfg.get("export_format") or "wav").lower()
        if fmt not in EXPORT_FORMATS:
            fmt = "wav"
        return {
            "export_dir": str(target),
            "default_dir": str(HOME / "takes"),
            "is_default": is_default,
            "available": target.is_dir() or not target.exists(),
            "auto_export": auto_export,
            "export_format": fmt,
            "mp3_available": bool(_find_ffmpeg_exe()),
        }

    def update_export_config(self, export_dir=None, auto_export=None, export_format=None):
        with self.lock:
            cfg = config()
            if export_dir is not None:
                raw = str(export_dir).strip().strip('"').strip("'").strip()
                if not raw:
                    private_dir(self.root)
                    cfg["export_dir"] = ""
                else:
                    if len(raw) > 240:
                        raise StudioError("目录路径太长，请选择更短的文件夹路径。")
                    candidate = Path(raw).expanduser()
                    if not candidate.is_absolute():
                        raise StudioError("请填写完整的绝对路径，例如 D:\\我的配音。")
                    target = candidate.resolve()
                    if target.exists() and not target.is_dir():
                        raise StudioError("导出路径不能是普通文件，请选择文件夹。")
                    try:
                        target.mkdir(parents=True, exist_ok=True)
                        probe = target / f".hachimic-write-test-{os.getpid()}"
                        probe.write_bytes(b"ok")
                        probe.unlink(missing_ok=True)
                    except OSError as exc:
                        raise StudioError(f"无法写入该目录（可能没有权限）：{target}") from exc
                    same_as_default = os.path.normcase(str(target)) == os.path.normcase(str(HOME / "takes"))
                    cfg["export_dir"] = "" if same_as_default else str(target)
            if auto_export is not None:
                cfg["auto_export"] = bool(auto_export)
            if export_format is not None:
                fmt = str(export_format).strip().lower()
                if fmt not in EXPORT_FORMATS:
                    raise StudioError("不支持的导出格式（仅支持 WAV / MP3）。")
                if fmt == "mp3" and not _find_ffmpeg_exe():
                    raise StudioError("切换 MP3 自动保存需要 FFmpeg，请先点「硬件体检」一键补装。")
                cfg["export_format"] = fmt
            save_json(CONFIG, cfg)
            return self.export_config()

    def open_export_dir(self):
        info = self.export_config()
        target = Path(info["export_dir"])
        try:
            target.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(str(target))
        except OSError as exc:
            raise StudioError(f"无法打开文件夹：{target}") from exc
        return info

    def reveal_export_file(self, path: str = "", name: str = ""):
        """Open Windows Explorer and highlight the exact exported audio file."""
        info = self.export_config()
        export_dir = Path(info["export_dir"]).resolve()
        takes_dir = (HOME / "takes").resolve()
        candidate = None
        if path:
            try:
                p = Path(str(path)).resolve()
                if p.is_file() and (export_dir in p.parents or takes_dir in p.parents):
                    candidate = p
            except OSError:
                pass
        if candidate is None and name:
            clean = Path(str(name).replace("\\", "/")).name
            p = (export_dir / clean).resolve()
            if p.is_file() and export_dir in p.parents:
                candidate = p
        if candidate is None:
            return self.open_export_dir()
        if sys.platform == "win32":
            subprocess.Popen(["explorer.exe", f"/select,{candidate}"])
        elif hasattr(os, "startfile"):
            os.startfile(str(candidate.parent))
        return {"revealed": str(candidate), "name": candidate.name, "dir": str(candidate.parent)}

    def export_wav_copy(self, record, wav_bytes: bytes):
        info = self.export_config()
        if not info["auto_export"]:
            return None
        target_dir = Path(info["export_dir"])
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        ts = time.strftime("%Y%m%d_%H%M%S", time.localtime(record.get("created") or time.time()))
        voice_part = sanitize_filename_part(record.get("name") or record.get("voice") or "哈基米", 12) or "哈基米"
        text_part = sanitize_filename_part(record.get("text") or "配音", 18) or "配音"
        stem = f"{ts}_{voice_part}_{text_part}"
        if info["export_format"] == "mp3" and _find_ffmpeg_exe():
            try:
                mp3_bytes = wav_to_mp3(wav_bytes)
                return write_unique(target_dir, stem, ".mp3", mp3_bytes)
            except StudioError:
                logging.warning("Auto MP3 export failed; falling back to WAV.")
        return write_unique(target_dir, stem, ".wav", wav_bytes)

    def save_manual_export(self, filename: str, raw_bytes: bytes, as_mp3: bool = False):
        info = self.export_config()
        target_dir = Path(info["export_dir"])
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StudioError(f"无法写入导出目录：{target_dir}") from exc
        base = Path(str(filename or "HachiMic.wav").replace("\\", "/")).name
        ext = Path(base).suffix.lower()
        if ext not in {".wav", ".mp3", ".zip", ".srt", ".json", ".txt"}:
            ext = ".wav"
        stem = sanitize_filename_part(Path(base).stem, 48) or time.strftime("HachiMic_%Y%m%d_%H%M%S")
        payload = raw_bytes
        if as_mp3:
            payload = wav_to_mp3(raw_bytes)
            ext = ".mp3"
        try:
            out_path = write_unique(target_dir, stem, ext, payload)
        except OSError as exc:
            raise StudioError(f"写入导出目录失败（磁盘已满或没有权限）：{target_dir}") from exc
        return {"path": str(out_path), "name": out_path.name, "dir": str(target_dir)}

    Archive._resolve_export_dir = staticmethod(_resolve_export_dir)
    Archive.export_config = export_config
    Archive.update_export_config = update_export_config
    Archive.open_export_dir = open_export_dir
    Archive.reveal_export_file = reveal_export_file
    Archive.export_wav_copy = export_wav_copy
    Archive.save_manual_export = save_manual_export

    orig_save = Archive.save

    def wrapped_save(self, record, pcm):
        orig_save(self, record, pcm)
        # If upstream clean Archive.save ran (without writing exported_file / export_error),
        # perform the best-effort auto-export here and update the metadata JSON.
        if "exported_file" not in record and "export_error" not in record:
            key = hachi_archive.check_id(record["id"])
            wav_bytes = audio.wav(pcm)
            with self.lock:
                try:
                    exported = self.export_wav_copy(record, wav_bytes)
                except (OSError, StudioError) as exc:
                    exported = None
                    record["export_error"] = "自动保存到导出目录失败，请检查目录是否存在且可写。"
                    logging.warning("Overlay auto export failed (%s)", type(exc).__name__)
                if exported is not None:
                    record["exported_file"] = str(exported)
                    record["exported_name"] = exported.name
                if "exported_file" in record or "export_error" in record:
                    save_json(self.root / f"{key}.json", record)
        cb = _DESKTOP_HOOKS.get("on_export")
        if callable(cb) and record.get("exported_name"):
            try:
                cb(record["exported_name"])
            except Exception:
                pass

    Archive.save = wrapped_save
    Archive._gemini_overlay = True


def _patch_torch_engine():
    """Apply Turing/Pascal FP32 safety guard + user-configured VRAM ceiling with safe CPU fallback."""
    try:
        from studio import torch_engine
    except Exception:
        return
    TorchSpeech = getattr(torch_engine, "TorchSpeech", None)
    if TorchSpeech is None or getattr(TorchSpeech, "_gemini_vram_guard", False):
        return

    # Upstream v0.4.0 picks float16 on pre-Ampere GPUs (RTX 20xx / GTX 16xx / 10xx), where
    # Qwen3-TTS activation outliers overflow FP16 -> NaN logits -> TensorCompare.cu crash.
    # Prefer emulated bfloat16 when supported (~2.6 GB peak VRAM, same exponent range as FP32),
    # otherwise fall back to float32. Ampere+ GPUs (RTX 30xx+) keep native bfloat16 untouched.
    orig_runtime = getattr(torch_engine, "runtime", None)
    if callable(orig_runtime) and not getattr(orig_runtime, "_gemini_fp32_guard", False):
        def safe_runtime(device):
            torch_mod, model_class, dtype = orig_runtime(device)
            if device == "cuda" and dtype == torch_mod.float16:
                if torch_mod.cuda.is_bf16_supported(including_emulation=True):
                    logging.info(
                        "GPU lacks native BF16; promoting PyTorch CUDA dtype from float16 to "
                        "emulated bfloat16 to prevent Qwen3-TTS FP16 NaN overflow while saving VRAM."
                    )
                    dtype = torch_mod.bfloat16
                else:
                    logging.info(
                        "GPU lacks BF16 support; promoting PyTorch CUDA dtype from float16 to "
                        "float32 to prevent Qwen3-TTS FP16 NaN overflow."
                    )
                    dtype = torch_mod.float32
            return torch_mod, model_class, dtype

        safe_runtime._gemini_fp32_guard = True
        torch_engine.runtime = safe_runtime

    orig_init = TorchSpeech.__init__

    def guarded_init(self, folder, device):
        limit_gb = get_client_prefs().get("vram_limit_gb", 0.0)
        if device == "cuda":
            try:
                import torch as _t
                if _t.cuda.is_available():
                    _, total_bytes = _t.cuda.mem_get_info()
                    if limit_gb > 0 and total_bytes > 0:
                        frac = min(1.0, max(0.15, (limit_gb * (1024 ** 3)) / total_bytes))
                        _t.cuda.set_per_process_memory_fraction(frac, 0)
                        logging.info("Applied user VRAM limit: %.1f GiB (%.1f%% of %.2f GiB)",
                                     limit_gb, frac * 100.0, total_bytes / (1024 ** 3))
                    else:
                        _t.cuda.set_per_process_memory_fraction(1.0, 0)
            except Exception as exc:
                logging.warning("Could not apply VRAM fraction (%s)", exc)
        try:
            return orig_init(self, folder, device)
        except Exception as exc:
            msg = str(exc).lower()
            if device == "cuda" and limit_gb > 0 and ("out of memory" in msg or "内存不足" in msg):
                logging.warning("CUDA OOM under %.1f GiB VRAM cap; falling back to CPU.", limit_gb)
                try:
                    import torch as _t
                    _t.cuda.empty_cache()
                except Exception:
                    pass
                return orig_init(self, folder, "cpu")
            raise

    TorchSpeech.__init__ = guarded_init
    TorchSpeech._gemini_vram_guard = True


def _patch_engine():
    from studio import engine as hachi_engine, renders as hachi_renders

    if getattr(hachi_engine, "_gemini_ggml_overlay", False):
        return
    orig_create = hachi_engine.create_speech

    def wrapped_create_speech(folder, device):
        if device in {"vulkan", "ggml-cpu"}:
            from client.ggml_engine import GgmlSpeech
            return GgmlSpeech(folder, device)
        return orig_create(folder, device)

    hachi_engine.create_speech = wrapped_create_speech
    # renders.py imports `create_speech` by name at module import time; patch its reference too.
    if hasattr(hachi_renders, "create_speech"):
        hachi_renders.create_speech = wrapped_create_speech
    hachi_engine._gemini_ggml_overlay = True


def _patch_service():
    from studio import models, service as hachi_service
    from studio.library import Library
    from studio.settings import CATALOG, WINDOWS, config

    Studio = hachi_service.Studio
    if getattr(Studio, "_gemini_overlay", False):
        return

    orig_init = Studio.__init__
    orig_status = Studio.status
    orig_act = Studio.act

    GGML_PROFILES = {"vulkan-06": "vulkan", "ggml-cpu-06": "ggml-cpu"}

    def _resolve_gguf_folder(cfg: dict) -> Path | None:
        from client import hardware_check as hw
        candidates = []
        raw = cfg.get("gguf06")
        if isinstance(raw, str) and raw.strip():
            candidates.append(Path(raw.strip()))
        candidates.append(hw.MODELS_DIR / "Qwen3-TTS-0.6B-GGUF-Q8")
        for cand in candidates:
            if (cand / hw.GGUF_TALKER_FILE).is_file() and (cand / hw.GGUF_CODEC_FILE).is_file():
                return cand
        return None

    def wrapped_init(self):
        cfg = hachi_service.config()
        prof = cfg.get("profile")
        if WINDOWS and prof in GGML_PROFILES:
            orig_cfg_fn = hachi_service.config
            shim_cfg = {**cfg, "profile": "cpu-06", "diagnostic": True}
            hachi_service.config = lambda: shim_cfg
            try:
                orig_init(self)
            finally:
                hachi_service.config = orig_cfg_fn
            from client import hardware_check as hw
            self.profile = prof
            # Re-enable bundled preset voice (diagnostic=True skips it inside orig_init).
            if self.library.builtin is None:
                self.library = Library(models.preset(cfg))
                self.renders.library = self.library
                self.preset_source = "external" if "kimi" in cfg else ("bundled" if self.library.builtin is not None else "missing")
            self.renders.device = GGML_PROFILES[prof]
            gguf_dir = _resolve_gguf_folder(cfg)
            self.renders.folder = gguf_dir if (gguf_dir and hw._check_ggml_runtime().get("installed")) else None
            # Restore ASR if enabled in user settings
            if cfg.get("with_asr"):
                asr = models.locate("asr", cfg, verify=WINDOWS)
                if asr:
                    self.recognition.folder = asr
            return

        missing_profile = WINDOWS and prof not in CATALOG["profiles"]
        if not missing_profile:
            return orig_init(self)
        # Allow booting in setup-needed mode even on unmodified upstream service.py.
        orig_cfg_fn = hachi_service.config
        shim_cfg = {**cfg, "profile": "cpu-06", "diagnostic": True}
        hachi_service.config = lambda: shim_cfg
        try:
            orig_init(self)
        finally:
            hachi_service.config = orig_cfg_fn
        self.profile = None

    def wrapped_status(self):
        from client import client_updater, updater
        st = orig_status(self)
        if st.get("profile") is None:
            st["profile"] = ""
        st["export"] = self.archive.export_config()
        st["update"] = updater.GLOBAL_UPDATER.summary()
        st["client_update"] = client_updater.CLIENT_UPDATER.summary()
        return st

    def wrapped_act(self, route, data):
        from client import client_updater, hardware_check as hw, installer_engine as eng, updater

        if route == "plan":
            if WINDOWS and (self.profile in GGML_PROFILES or self.profile not in CATALOG["profiles"]):
                plan = models.plan(profile="cpu-06", with_asr=bool(self.recognition.folder))
                gguf_state = hw._check_gguf_model("Qwen3-TTS-0.6B-GGUF-Q8")
                ggml_rt = hw._check_ggml_runtime()
                gguf_ready = bool(gguf_state.get("installed") and ggml_rt.get("installed"))
                total_b = 1_283_721_120
                gguf_comp = {
                    "id": "gguf06",
                    "label": "Qwen3-TTS 0.6B Q8 · GGUF 量化模型",
                    "optional": False,
                    "selected": True,
                    "ready": gguf_ready,
                    "verified": gguf_ready,
                    "source": "managed" if gguf_ready else "missing",
                    "total_bytes": total_b,
                    "download_bytes": 0 if gguf_ready else total_b,
                    "copy_bytes": 0,
                    "extra_disk_bytes": 0 if gguf_ready else total_b,
                    "replaced_bytes": 0,
                    "repo": "Serveurperso/Qwen3-TTS-GGUF",
                    "revision": "main",
                }
                comps = list(plan.get("components") or [])
                if comps:
                    comps[0] = gguf_comp
                else:
                    comps = [gguf_comp]
                plan["components"] = comps
                plan["profile"] = self.profile or ""
                plan["runtime"] = bool(ggml_rt.get("installed"))
                return plan
            return orig_act(self, route, data)

        if route == "export-settings":
            return self.archive.update_export_config(
                export_dir=data.get("export_dir") if "export_dir" in data else None,
                auto_export=data.get("auto_export") if "auto_export" in data else None,
                export_format=data.get("export_format") if "export_format" in data else None,
            )
        if route == "open-export-dir":
            return self.archive.open_export_dir()
        if route == "reveal-export":
            return self.archive.reveal_export_file(
                path=str(data.get("path") or ""),
                name=str(data.get("name") or ""),
            )
        if route == "save-export":
            raw = base64.b64decode(data["data_b64"], validate=True)
            return self.archive.save_manual_export(
                data.get("filename", "HachiMic.wav"),
                raw,
                as_mp3=bool(data.get("as_mp3")),
            )
        if route == "export-mp3":
            if data.get("id"):
                wav_bytes = self.sound(data["id"])
                return self.archive.save_manual_export(data.get("filename", "HachiMic.mp3"), wav_bytes, as_mp3=True)
            raw = base64.b64decode(data["data_b64"], validate=True)
            return self.archive.save_manual_export(data.get("filename", "HachiMic.mp3"), raw, as_mp3=True)
        if route == "diagnostic-report":
            return {"report": build_diagnostic_report(self)}
        if route == "hardware-check":
            return hw.run_diagnostics(check_network=bool(data.get("check_network")))
        if route == "setup-status":
            return eng.GLOBAL_RUNNER.snapshot()
        if route == "setup-start":
            profile = str(data.get("profile") or "").strip()
            source = str(data.get("source") or "modelscope").strip()
            create_shortcut = data.get("create_shortcut", True) is not False

            def on_done(spec, model_dir):
                old_eng = self.renders.engine
                self.renders.engine = None
                if old_eng is not None:
                    try:
                        old_eng.forget()
                    except Exception:
                        pass
                self.profile = spec["id"]
                self.renders.device = spec["device"]
                self.renders.folder = model_dir
                self.library = Library(models.preset(config()))
                self.renders.library = self.library

            return eng.GLOBAL_RUNNER.start(
                profile=profile, source=source, create_shortcut=create_shortcut, on_done=on_done,
            )
        if route == "update-check":
            return updater.GLOBAL_UPDATER.check(
                force=bool(data.get("force", True)),
                channel=data.get("channel"),
            )
        if route == "update-settings":
            return updater.GLOBAL_UPDATER.update_settings(
                channel=data.get("channel"),
                auto_check=data.get("auto_check") if "auto_check" in data else None,
                auto_apply=data.get("auto_apply") if "auto_apply" in data else None,
            )
        if route == "update-apply":
            return updater.GLOBAL_UPDATER.start_update(channel=data.get("channel"))
        if route == "update-status":
            return updater.GLOBAL_UPDATER.snapshot()
        if route == "update-rollback":
            return updater.GLOBAL_UPDATER.rollback()
        if route == "client-update-check":
            return client_updater.CLIENT_UPDATER.check(force=bool(data.get("force", True)))
        if route == "client-update-settings":
            return client_updater.CLIENT_UPDATER.update_settings(
                auto_check=data.get("auto_check") if "auto_check" in data else None,
                auto_prompt=data.get("auto_prompt") if "auto_prompt" in data else None,
                auto_apply=data.get("auto_apply") if "auto_apply" in data else None,
                skipped_version=data.get("skipped_version") if "skipped_version" in data else None,
            )
        if route == "client-update-apply":
            return client_updater.CLIENT_UPDATER.start_update()
        if route == "client-update-status":
            return client_updater.CLIENT_UPDATER.snapshot()
        if route == "client-update-rollback":
            return client_updater.CLIENT_UPDATER.rollback()
        if route == "client-update-skip":
            ver = str(data.get("version") or "").strip()
            return client_updater.CLIENT_UPDATER.update_settings(skipped_version=ver)
        if route == "client-prefs":
            updated = set_client_prefs(
                close_action=data.get("close_action") if "close_action" in data else None,
                vram_limit_gb=data.get("vram_limit_gb") if "vram_limit_gb" in data else None,
            )
            # If user adjusted VRAM limit while idle, drop cached GPU model so the new cap takes effect next render.
            if "vram_limit_gb" in data:
                jobs = getattr(self.renders, "jobs", {})
                busy = any(not j.done.is_set() for j in list(jobs.values()))
                if not busy and self.renders.engine is not None:
                    try:
                        self.renders.engine.forget()
                    except Exception:
                        pass
                    self.renders.engine = None
                    try:
                        import gc
                        gc.collect()
                        import torch as _t
                        if _t.cuda.is_available():
                            _t.cuda.empty_cache()
                    except Exception:
                        pass
            return updated
        if route == "cache-info":
            return cache_info()
        if route == "clear-cache":
            return clear_install_cache()
        if route == "asr-status":
            return eng.ASR_INSTALLER.snapshot()
        if route == "asr-install":
            def on_asr_done(asr_dir):
                self.recognition.folder = asr_dir
                self.recognition.decoder = None
            return eng.ASR_INSTALLER.start(on_done=on_asr_done)
        return orig_act(self, route, data)

    Studio.__init__ = wrapped_init
    Studio.status = wrapped_status
    Studio.act = wrapped_act
    Studio._gemini_overlay = True


def _inject_gemini_html(raw: bytes) -> bytes:
    """Inject desktop theme & client scripts into upstream index.html when absent."""
    html = raw.decode("utf-8", errors="replace")
    head_add = []
    if "theme-boot.js" not in html:
        head_add.append('  <meta name="color-scheme" content="light dark">\n  <script src="/theme-boot.js"></script>')
    if "gemini-theme.css" not in html:
        head_add.append('  <link rel="stylesheet" href="/styles/gemini-theme.css">')
    if "gemini-client.js" not in html:
        head_add.append('  <script type="module" src="/gemini-client.js"></script>')
    if "<title>HachiMic 哈基麦</title>" in html:
        html = html.replace(
            "<title>HachiMic 哈基麦</title>",
            "<title>HachiMic 哈基麦 · 配音工作室</title>",
            1,
        )
    if head_add and "</head>" in html:
        html = html.replace("</head>", "\n".join(head_add) + "\n</head>", 1)
    return html.encode("utf-8")


def _patch_server():
    from studio import server as hachi_server
    from studio.settings import WEB

    hachi_server.MAX_BODY = max(getattr(hachi_server, "MAX_BODY", 8 * 1024 * 1024), 96 * 1024 * 1024)
    # Upstream HachiMic omits .png/.webp (and utf-8 charset on .js/.css); ensure desktop PNG
    # avatars/mascots and Chinese JS/CSS strings always serve with HTTP 200 and proper MIME.
    hachi_server.TYPES.update({
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
    })
    Handler = hachi_server.Handler
    if getattr(Handler, "_gemini_overlay", False):
        return

    orig_fetch = Handler.fetch

    def wrapped_fetch(self):
        from client import client_updater, hardware_check as hw, installer_engine as eng, updater

        path = urlsplit(self.path).path
        studio = self.server.studio
        if path == "/api/export-settings":
            return self.send_data(studio.archive.export_config())
        if path == "/api/hardware-check":
            return self.send_data(hw.run_diagnostics(check_network=("net=1" in self.path)))
        if path == "/api/setup-status":
            return self.send_data(eng.GLOBAL_RUNNER.snapshot())
        if path == "/api/update-status":
            return self.send_data(updater.GLOBAL_UPDATER.snapshot())
        if path == "/api/update-check":
            force = "force=1" in self.path
            return self.send_data(updater.GLOBAL_UPDATER.check(force=force))
        if path == "/api/client-update-status":
            return self.send_data(client_updater.CLIENT_UPDATER.snapshot())
        if path == "/api/client-update-check":
            force = "force=1" in self.path
            return self.send_data(client_updater.CLIENT_UPDATER.check(force=force))
        if path == "/api/client-prefs":
            return self.send_data(get_client_prefs())
        if path == "/api/cache-info":
            return self.send_data(cache_info())
        if path == "/api/asr-status":
            return self.send_data(eng.ASR_INSTALLER.snapshot())
        if path == "/api/diagnostic-report":
            return self.send_data({"report": build_diagnostic_report(studio)})
        if path in hachi_server.PAGES:
            idx = WEB / "index.html"
            if idx.is_file():
                return self.send_data(_inject_gemini_html(idx.read_bytes()), hachi_server.TYPES[".html"])
        return orig_fetch(self)

    orig_post = Handler.post

    def wrapped_post(self, route, data):
        if route == "show-window":
            if not hmac.compare_digest(self.headers.get("X-Voice-Control", ""), self.server.token):
                return self.send_error(403)
            cb = _DESKTOP_HOOKS.get("show_window")
            if callable(cb):
                cb()
                return self.send_data({"shown": True})
            return self.send_data({"shown": False})
        return orig_post(self, route, data)

    Handler.fetch = wrapped_fetch
    Handler.post = wrapped_post
    Handler._gemini_overlay = True


def install_overlay():
    """Idempotently attach all desktop overlay hooks onto HachiMic's studio modules."""
    global _INSTALLED
    if _INSTALLED:
        return
    _patch_archive()
    _patch_torch_engine()
    _patch_engine()
    _patch_service()
    _patch_server()
    _INSTALLED = True

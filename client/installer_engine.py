"""One-click environment & model installer for HachiMic Desktop Client.

Supports both:
- Fresh machine installation (downloads uv, isolated Python 3.12, PyTorch CUDA/CPU, qwen-tts,
  pywebview, Qwen3-TTS weights from ModelScope or HuggingFace, imports 4 Hakimi voices,
  creates Desktop shortcut with app .ico).
- In-app model switching / environment repair with live progress & log streaming.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import hardware_check as hw

BASE_DIR = Path(__file__).resolve().parent.parent
HACHI_DIR = BASE_DIR / "HachiMic"
VOICE_HOME = BASE_DIR / "hachimic-home"
MODELS_DIR = BASE_DIR / "models"
TOOLS_DIR = BASE_DIR / "tools"
UV_DIR = TOOLS_DIR / "uv"
UV_EXE = UV_DIR / "uv.exe"
VENV_DIR = BASE_DIR / "venv-qwen"
ICON_PATH = BASE_DIR / "client" / "gemini_app.ico"
CLIENT_SCRIPT = BASE_DIR / "client" / "hachimic_desktop.py"
CATALOG_FILE = HACHI_DIR / "studio" / "catalog.json"
UV_GITHUB_URL = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
FFMPEG_DIR = TOOLS_DIR / "ffmpeg" / "bin"
GGML_BIN_DIR = TOOLS_DIR / "qwentts-ggml"
GGML_VULKAN_ZIP_URL = "https://github.com/serenasuki/HachiMic-Desktop/releases/download/v1.2.0/qwentts-f7e9ad5-windows-x64-vulkan.zip"
GGML_VULKAN_ZIP_SHA256 = "2ed6cc914b7d6ac90651de6af762a0781d1d6124ea3c90c46729a6696d594372"
GGML_MIRROR_PREFIXES = ("https://ghfast.top/", "https://gh-proxy.com/", "")
GGUF_REPO = "Serveurperso/Qwen3-TTS-GGUF"
GGUF_06_FILES = (
    ("qwen-tokenizer-12hz-Q8_0.gguf", 291_169_504),
    ("qwen-talker-0.6b-base-Q8_0.gguf", 992_551_616),
)
# PyPI is usually reachable (and mirrored in mainland China) when GitHub is slow/blocked.
PYPI_MIRRORS = ["", "https://pypi.tuna.tsinghua.edu.cn/simple", "https://mirrors.aliyun.com/pypi/simple"]


class InstallCancelled(RuntimeError):
    pass


def _ps_quote(value) -> str:
    """Single-quoted PowerShell literal (paths may contain ' on some machines)."""
    return "'" + str(value).replace("'", "''") + "'"


class SetupRunner:
    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._proc = None
        self._cancel = threading.Event()
        self.state = {
            "status": "idle",  # idle | running | done | error
            "percent": 0,
            "stage": "准备就绪",
            "error": "",
            "profile": "",
            "source": "modelscope",
            "logs": [],
            "started_at": 0,
            "finished_at": 0,
        }

    def snapshot(self):
        with self._lock:
            return {**self.state, "logs": list(self.state["logs"][-120:])}

    def _log(self, msg: str, stage: str = None, percent: int = None):
        ts = time.strftime("%H:%M:%S")
        with self._lock:
            self.state["logs"].append(f"[{ts}] {msg}")
            if len(self.state["logs"]) > 300:
                self.state["logs"] = self.state["logs"][-200:]
            if stage is not None:
                self.state["stage"] = stage
            if percent is not None:
                self.state["percent"] = max(0, min(100, int(percent)))

    def cancel(self):
        """Stop the running install (window closed). Kills the current child process tree."""
        self._cancel.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
                else:
                    proc.kill()
            except Exception:
                pass

    def start(self, profile: str = "", source: str = "modelscope", create_shortcut: bool = True, on_done=None):
        with self._lock:
            if self.state["status"] == "running":
                return {**self.state, "logs": list(self.state["logs"][-120:])}
        diag = hw.run_diagnostics(check_network=False)
        with self._lock:
            if self.state["status"] == "running":
                return {**self.state, "logs": list(self.state["logs"][-120:])}
            self._cancel.clear()
            valid_profiles = {"cuda-06", "cuda-17", "vulkan-06", "ggml-cpu-06", "cpu-06"}
            chosen_profile = profile if profile in valid_profiles else diag["recommended_profile"]
            chosen_source = source if source in {"modelscope", "huggingface"} else "modelscope"
            self.state = {
                "status": "running",
                "percent": 2,
                "stage": "正在初始化安装任务…",
                "error": "",
                "profile": chosen_profile,
                "source": chosen_source,
                "logs": [],
                "started_at": int(time.time()),
                "finished_at": 0,
            }
        self._thread = threading.Thread(
            target=self._run,
            args=(chosen_profile, chosen_source, bool(create_shortcut), diag, on_done),
            daemon=True,
        )
        self._thread.start()
        return self.snapshot()

    def _exec(self, cmd, env=None, cwd=None):
        merged_env = os.environ.copy()
        if env:
            merged_env.update(env)
        merged_env["PYTHONIOENCODING"] = "utf-8"
        kwargs = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "env": merged_env,
            "cwd": str(cwd or BASE_DIR),
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        if self._cancel.is_set():
            raise InstallCancelled("安装已取消。")
        proc = subprocess.Popen(cmd, **kwargs)
        self._proc = proc
        assert proc.stdout is not None
        last = ""
        for line in proc.stdout:
            clean = line.strip()
            # Collapse noisy progress-bar redraws so the log stays readable.
            if clean and clean != last:
                self._log(clean[:400])
                last = clean
        code = proc.wait()
        self._proc = None
        if self._cancel.is_set():
            raise InstallCancelled("安装已取消。")
        if code != 0:
            raise RuntimeError(f"命令执行失败（退出码 {code}）：{' '.join(str(x) for x in cmd[:4])}")

    def _pip(self, py_exe, packages, uv_env, extra=None, mirrors=True):
        """uv pip install with automatic PyPI mirror fallback (official -> Tsinghua -> Aliyun)."""
        last_exc = None
        for mirror in (PYPI_MIRRORS if mirrors else [""]):
            cmd = [str(UV_EXE), "pip", "install", "--python", str(py_exe), *packages, *(extra or [])]
            if mirror:
                cmd += ["--index-url", mirror]
                self._log(f"切换 PyPI 镜像重试：{mirror}")
            try:
                self._exec(cmd, env=uv_env)
                return
            except InstallCancelled:
                raise
            except RuntimeError as exc:
                last_exc = exc
        raise last_exc

    def _download(self, url, dest: Path, timeout=60):
        req = urllib.request.Request(url, headers={"User-Agent": "HachiMic-Installer/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f, 1024 * 256)

    def _ensure_uv(self):
        if UV_EXE.is_file():
            self._log(f"复用已有 uv：{UV_EXE}", "检查包管理器 uv", 10)
            return
        self._log("正在下载独立 uv 包管理器（约 25 MB）…", "下载 uv 包管理器", 8)
        UV_DIR.mkdir(parents=True, exist_ok=True)
        zip_path = UV_DIR / "uv.zip"
        try:
            self._download(UV_GITHUB_URL, zip_path)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(str(UV_DIR))
        except Exception as exc:
            self._log(f"GitHub 下载 uv 失败（{type(exc).__name__}），改用 PyPI 校验版 wheel…")
            self._uv_from_pypi(zip_path)
        finally:
            zip_path.unlink(missing_ok=True)
        if not UV_EXE.is_file():
            raise RuntimeError("uv 下载或解压失败，请检查网络连接。")
        self._log("uv 已就绪。", "uv 安装完成", 14)

    def _uv_from_pypi(self, wheel_path: Path):
        spec = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))["uv"]
        urls = [spec["url"], spec["url"].replace("https://files.pythonhosted.org/", "https://pypi.tuna.tsinghua.edu.cn/")]
        for url in urls:
            try:
                self._download(url, wheel_path, timeout=90)
                digest = hashlib.sha256(wheel_path.read_bytes()).hexdigest()
                if digest != spec["sha256"]:
                    raise RuntimeError("sha256 mismatch")
                with zipfile.ZipFile(wheel_path) as zf:
                    member = next(n for n in zf.namelist() if n.endswith("/uv.exe") or n == "uv.exe")
                    UV_EXE.write_bytes(zf.read(member))
                return
            except Exception as exc:
                self._log(f"从 {url.split('/')[2]} 获取 uv 失败：{type(exc).__name__}")

    def _ensure_vcredist(self):
        """Auto-install Microsoft VC++ 2015-2022 x64 runtime on bare Windows PCs if missing."""
        if sys.platform != "win32":
            return
        if hw._detect_vcredist().get("installed"):
            self._log("Microsoft VC++ 2015-2022 运行库已就绪。", "检查系统运行库", 7)
            return
        self._log("检测到缺少 VC++ 2015-2022 运行库，正在自动下载并安装（可能弹出管理员授权确认）…", "补装 VC++ 运行库", 7)
        installer = TOOLS_DIR / "vc_redist.x64.exe"
        TOOLS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            self._download(VC_REDIST_URL, installer, timeout=120)
            ps = f"Start-Process -FilePath {_ps_quote(installer)} -ArgumentList '/install /passive /norestart' -Verb RunAs -Wait"
            self._exec(["powershell.exe", "-NoProfile", "-Command", ps])
        except InstallCancelled:
            raise
        except Exception as exc:
            self._log(f"警告：VC++ 运行库自动安装未完成（{exc}），将继续尝试配置。")
        finally:
            installer.unlink(missing_ok=True)
        if hw._detect_vcredist().get("installed"):
            self._log("Microsoft VC++ 2015-2022 运行库安装成功！", "VC++ 运行库就绪", 10)
        else:
            self._log("提示：如后续加载 PyTorch 报错，请手动运行微软官方 VC++ 2015-2022 x64 安装包。")

    def _torch_mirror_candidates(self, idx: str, source: str) -> list[tuple[str, list[str], str]]:
        """Return ordered (label, uv_extra_args, version_suffix) candidates for installing PyTorch."""
        if idx == "cpu":
            cn = [
                ("清华 PyPI 镜像", ["--index-url", "https://pypi.tuna.tsinghua.edu.cn/simple"], ""),
                ("阿里云 PyPI 镜像", ["--index-url", "https://mirrors.aliyun.com/pypi/simple"], ""),
                ("PyTorch 官方 CPU 源", ["--index-url", "https://download.pytorch.org/whl/cpu"], "+cpu"),
            ]
            intl = [cn[2], cn[0], cn[1]]
            return cn if source == "modelscope" else intl

        suffix = f"+{idx}"
        nju = (
            "南京大学 PyTorch 镜像",
            ["--index-url", f"https://mirrors.nju.edu.cn/pytorch/whl/{idx}",
             "--extra-index-url", "https://pypi.tuna.tsinghua.edu.cn/simple",
             "--index-strategy", "unsafe-best-match"],
            suffix,
        )
        aliyun = (
            "阿里云 PyTorch 镜像",
            ["--find-links", f"https://mirrors.aliyun.com/pytorch-wheels/{idx}/",
             "--index-url", "https://pypi.tuna.tsinghua.edu.cn/simple"],
            suffix,
        )
        official = ("PyTorch 官方源", ["--index-url", f"https://download.pytorch.org/whl/{idx}"], suffix)
        return [nju, aliyun, official] if source == "modelscope" else [official, nju, aliyun]

    def _install_pytorch(self, py_exe: Path, idx: str, versions: dict, source: str, uv_env: dict, wrong_flavor: bool):
        reinstall = ["--reinstall-package", "torch", "--reinstall-package", "torchaudio"] if wrong_flavor else []
        last_exc = None
        for label, extra, suffix in self._torch_mirror_candidates(idx, source):
            pkgs = [f"torch=={versions['torch']}{suffix}", f"torchaudio=={versions['torchaudio']}{suffix}"]
            self._log(f"尝试通过「{label}」下载安装 PyTorch {versions['torch']} ({idx})…", f"安装 PyTorch ({idx})", 30)
            try:
                self._pip(py_exe, pkgs, uv_env, extra=[*extra, *reinstall], mirrors=False)
                return
            except InstallCancelled:
                raise
            except RuntimeError as exc:
                last_exc = exc
                self._log(f"「{label}」安装失败，自动切换下一镜像线路…")
        raise last_exc

    def _ensure_ffmpeg(self, py_exe: Path, uv_env: dict):
        """Ensure portable FFmpeg is available so 0.7x~1.5x tempo works out of the box on fresh PCs."""
        cur = hw._detect_ffmpeg()
        if cur.get("installed"):
            self._log(f"FFmpeg 已就绪：{cur['path']}", "检查 FFmpeg", 63)
            return
        self._log("未检测到 FFmpeg，正在自动补装便携版（约 25 MB，用于 0.7×~1.5× 变速配音）…", "补装便携版 FFmpeg", 60)
        try:
            self._pip(py_exe, ["imageio-ffmpeg"], uv_env)
            FFMPEG_DIR.mkdir(parents=True, exist_ok=True)
            dst = FFMPEG_DIR / "ffmpeg.exe"
            copy_code = (
                "import shutil, imageio_ffmpeg; "
                f"src = imageio_ffmpeg.get_ffmpeg_exe(); shutil.copy2(src, {str(dst)!r}); print('FFmpeg ready:', src)"
            )
            self._exec([str(py_exe), "-c", copy_code])
            if dst.is_file():
                ff_dir = str(FFMPEG_DIR)
                if ff_dir not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = ff_dir + os.pathsep + os.environ.get("PATH", "")
                self._log(f"便携版 FFmpeg 已就绪：{dst}", "FFmpeg 已就绪", 64)
        except InstallCancelled:
            raise
        except Exception as exc:
            # FFmpeg is optional (only for speed control); never fail the main install because of it.
            self._log(f"提示：便携版 FFmpeg 自动补装跳过（{exc}），不影响 1.0× 原速配音。")

    def _ensure_venv(self, spec: dict, diag: dict, source: str = "modelscope"):
        py_exe = VENV_DIR / "Scripts" / "python.exe"
        uv_env = {
            "UV_PYTHON_INSTALL_DIR": str(TOOLS_DIR / "python"),
            "UV_CACHE_DIR": str(TOOLS_DIR / "uv-cache"),
        }
        if not py_exe.is_file():
            self._log("正在创建隔离 Python 3.12 环境…", "创建 Python 3.12 虚拟环境", 18)
            try:
                self._exec([str(UV_EXE), "venv", str(VENV_DIR), "--python", "3.12", "--seed"], env=uv_env)
            except RuntimeError:
                if self._cancel.is_set():
                    raise
                # GitHub (python-build-standalone) unreachable: retry through the npmmirror copy.
                self._log("\u4ece GitHub \u83b7\u53d6 Python 3.12 \u5931\u8d25\uff0c\u6539\u7528\u56fd\u5185\u955c\u50cf\u91cd\u8bd5\u2026")
                shutil.rmtree(VENV_DIR, ignore_errors=True)
                mirror_env = {**uv_env, "UV_PYTHON_INSTALL_MIRROR":
                              "https://registry.npmmirror.com/-/binary/python-build-standalone"}
                self._exec([str(UV_EXE), "venv", str(VENV_DIR), "--python", "3.12", "--seed"], env=mirror_env)
        else:
            self._log("检测到已有隔离 Python 环境，将校验并补齐缺失依赖。", "检查 Python 环境", 20)

        if spec.get("engine") == "ggml":
            self._log("当前选择 GGML 量化方案，无需下载 2.5 GB PyTorch，仅安装轻量级桌面与音频依赖…", "安装轻量级运行依赖", 32)
            self._pip(py_exe, ["pywebview", "pillow", "numpy", "scipy", "soundfile"], uv_env)
            self._ensure_ffmpeg(py_exe, uv_env)
            self._log("轻量级 Python 环境已就绪。", "依赖环境就绪", 48)
            return

        # Decide PyTorch wheel index (cu128 / cu124 / cu118 / cpu) + matching torch version
        want_cuda = spec["device"] == "cuda"
        idx = diag.get("pytorch_index", "cpu") if want_cuda else "cpu"
        if want_cuda and idx == "cpu":
            self._log("当前显卡/驱动不满足 CUDA 要求，将安装 CPU 版 PyTorch（运行时自动回退 CPU）。")
        versions = hw.TORCH_MATRIX.get(idx, hw.TORCH_MATRIX["cpu"])
        env_now = hw._check_runtime_env()
        have = env_now["torch"] or ""
        wrong_flavor = bool(have) and (
            (idx != "cpu" and not env_now["cuda_ready"]) or (not have.startswith(versions["torch"]))
        )
        need_torch = (not have) or wrong_flavor
        if need_torch:
            self._install_pytorch(py_exe, idx, versions, source, uv_env, wrong_flavor)
        else:
            self._log(f"PyTorch {have} 已就绪，跳过重复下载。", "PyTorch 已就绪", 45)

        self._log("正在安装/校验 qwen-tts、pywebview、Pillow 与下载组件…", "安装配音与客户端核心依赖", 52)
        self._pip(py_exe, [
            "qwen-tts==0.1.1", "transformers==4.57.3", "accelerate==1.12.0",
            "onnxruntime", "soundfile", "librosa", "pywebview", "pillow",
            "huggingface-hub", "modelscope",
        ], uv_env)
        self._ensure_ffmpeg(py_exe, uv_env)
        self._log("Python 依赖环境全部就绪。", "依赖环境就绪", 65)

    @staticmethod
    def _dir_bytes(root: Path) -> int:
        total = 0
        if not root.exists():
            return 0
        for p in root.rglob("*"):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                continue
        return total

    @staticmethod
    def _expected_model_bytes(spec: dict) -> int:
        manifest_file = HACHI_DIR / "studio" / "models.json"
        if manifest_file.is_file():
            try:
                manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
                specs = manifest.get(spec["model_key"], {})
                total = sum(int(v.get("size", 0)) for v in specs.values())
                if total > 0:
                    return total
            except Exception:
                pass
        return int(float(spec.get("model_gb") or spec.get("download_gb") or 2.9) * (1024 ** 3))

    def _ensure_model(self, spec: dict, source: str):
        model_dir = MODELS_DIR / spec["model_dir_name"]
        state = hw._check_model_dir(spec["model_dir_name"], spec["model_key"])
        if state["installed"]:
            self._log(f"模型 {spec['model_dir_name']} 已完整存在，跳过下载。", "复用已有模型", 82)
            return model_dir

        MODELS_DIR.mkdir(parents=True, exist_ok=True)
        py_exe = VENV_DIR / "Scripts" / "python.exe"
        expected_bytes = self._expected_model_bytes(spec)
        expected_gb = expected_bytes / (1024 ** 3)
        self._log(
            f"正在从 {'国内高速通道（ModelScope）' if source == 'modelscope' else '海外官方通道（HuggingFace）'} 下载 {spec['model_dir_name']}（约 {expected_gb:.2f} GB，支持断点续传）…",
            f"下载模型 {spec['model_label']}（0.00 / {expected_gb:.2f} GB）",
            66,
        )

        # Background size & speed watcher so users see real MB/s and smooth progress instead of a frozen bar.
        stop_watch = threading.Event()

        def watch_progress():
            samples = []
            while not stop_watch.is_set():
                now = time.monotonic()
                cur = self._dir_bytes(model_dir)
                samples.append((now, cur))
                if len(samples) > 4:
                    samples.pop(0)
                speed_bps = 0.0
                if len(samples) >= 2:
                    dt = samples[-1][0] - samples[0][0]
                    db = max(0, samples[-1][1] - samples[0][1])
                    if dt > 0.2:
                        speed_bps = db / dt
                ratio = min(0.99, cur / expected_bytes) if expected_bytes > 0 else 0.0
                pct = 66 + int(ratio * 19)  # 66% -> 85%
                done_gb = cur / (1024 ** 3)
                speed_mb = speed_bps / (1024 ** 2)
                speed_txt = f" · {speed_mb:.1f} MB/s" if speed_mb >= 0.05 else " · 连接中…"
                stage_txt = f"下载模型 {spec['model_label']} · 已下载 {done_gb:.2f} / {expected_gb:.2f} GB{speed_txt}"
                with self._lock:
                    if self.state["status"] == "running":
                        self.state["stage"] = stage_txt
                        self.state["percent"] = max(self.state["percent"], pct)
                stop_watch.wait(1.0)

        watcher = threading.Thread(target=watch_progress, daemon=True, name="model-dl-watch")
        watcher.start()

        if source == "modelscope":
            dl_code = (
                "from modelscope.hub.snapshot_download import snapshot_download; "
                f"p = snapshot_download({spec['ms_repo']!r}, local_dir={str(model_dir)!r}); "
                "print('Downloaded:', p)"
            )
        else:
            dl_code = (
                "from huggingface_hub import snapshot_download; "
                f"p = snapshot_download({spec['hf_repo']!r}, local_dir={str(model_dir)!r}); "
                "print('Downloaded:', p)"
            )
        try:
            try:
                self._exec([str(py_exe), "-u", "-c", dl_code])
            except InstallCancelled:
                raise
            except RuntimeError:
                # Automatic one-shot fallback to the other source (resumes the partial download).
                other = "huggingface" if source == "modelscope" else "modelscope"
                self._log(f"当前下载源失败，自动切换到 {'海外官方通道' if other == 'huggingface' else '国内高速通道'} 继续下载…")
                repo = spec["hf_repo"] if other == "huggingface" else spec["ms_repo"]
                mod = "huggingface_hub" if other == "huggingface" else "modelscope.hub.snapshot_download"
                self._exec([str(py_exe), "-u", "-c",
                            f"from {mod} import snapshot_download; "
                            f"print('Downloaded:', snapshot_download({repo!r}, local_dir={str(model_dir)!r}))"])
        finally:
            stop_watch.set()
            watcher.join(timeout=1.5)

        after = hw._check_model_dir(spec["model_dir_name"], spec["model_key"])
        if not after["installed"]:
            raise RuntimeError(f"模型 {spec['model_dir_name']} 下载后校验不完整，请重试或切换下载源。")
        self._log(f"模型 {spec['model_dir_name']} 下载并校验完成！", "模型校验通过", 86)
        return model_dir

    def _configure_hachimic(self, spec: dict, model_dir: Path):
        self._log("正在写入配置并预导入 4 种哈基米参考音色…", "配置工作室与 4 种哈基米语气", 90)
        VOICE_HOME.mkdir(parents=True, exist_ok=True)
        (VOICE_HOME / "voices").mkdir(parents=True, exist_ok=True)
        (VOICE_HOME / "takes").mkdir(parents=True, exist_ok=True)

        cfg_path = VOICE_HOME / "settings.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
        cfg["profile"] = spec["id"]
        cfg[spec["model_key"]] = str(model_dir)
        cfg.setdefault("with_asr", False)
        cfg.setdefault("export_dir", "")  # empty = portable default hachimic-home\takes
        cfg.setdefault("auto_export", True)
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        # Import the 3 extra Hakimi reference voices via HachiMic's own audio module
        py_exe = VENV_DIR / "Scripts" / "python.exe"
        hachi, home = repr(str(HACHI_DIR)), repr(str(VOICE_HOME))
        import_code = f"""
import base64, hashlib, json, sys, time
from pathlib import Path
sys.path.insert(0, {hachi})
import os
os.environ['VOICE_HOME'] = {home}
from studio import audio, settings
home = Path({home})
ref_dir = Path({hachi}) / 'examples' / 'references'
refs = [
    ('哈基米 · 反转吐槽', ref_dir / '反转吐槽.wav', ref_dir / '反转吐槽.txt'),
    ('哈基米 · 平稳讲解', ref_dir / '平稳讲解.wav', ref_dir / '平稳讲解.txt'),
    ('哈基米 · 晚安收尾', ref_dir / '晚安收尾.wav', ref_dir / '晚安收尾.txt'),
]
for name, wav_p, txt_p in refs:
    if not wav_p.is_file() or not txt_p.is_file():
        continue
    key = hashlib.md5(name.encode('utf-8')).hexdigest()
    out = home / 'voices' / f'{{key}}.voice'
    if out.is_file():
        continue
    pcm = audio.prepare_reference(audio.decode_wav(wav_p.read_bytes(), limit=20))
    txt = txt_p.read_text(encoding='utf-8').strip()
    settings.save_json(out, {{'version': 1, 'name': name, 'text': txt, 'consent_at': int(time.time()), 'pcm': base64.b64encode(pcm).decode('ascii')}})
print('Hakimi 4 voices ready.')
"""
        self._exec([str(py_exe), "-c", import_code])

    def _create_desktop_shortcut(self):
        if sys.platform != "win32":
            return
        self._log("正在创建桌面客户端快捷方式…", "创建桌面快捷方式", 96)
        app_exe = BASE_DIR / "HachiMic配音工作室.exe"
        pyw = VENV_DIR / "Scripts" / "pythonw.exe"
        icon = (BASE_DIR / "client" / "app_icon.ico") if (BASE_DIR / "client" / "app_icon.ico").is_file() else (ICON_PATH if ICON_PATH.is_file() else "")
        target = app_exe if app_exe.is_file() else pyw
        args = "" if app_exe.is_file() else (chr(34) + str(CLIENT_SCRIPT) + chr(34))
        work_dir = BASE_DIR if app_exe.is_file() else HACHI_DIR
        ps = (
            "$d=[Environment]::GetFolderPath('Desktop');"
            "$s=New-Object -ComObject WScript.Shell;"
            "$lnk=Join-Path $d '打开 HachiMic 配音工作室.lnk';"
            "$sc=$s.CreateShortcut($lnk);"
            f"$sc.TargetPath={_ps_quote(target)};"
            f"$sc.Arguments={_ps_quote(args)};"
            f"$sc.WorkingDirectory={_ps_quote(work_dir)};"
            + (f"$sc.IconLocation={_ps_quote(str(icon) + ',0')};" if icon else "")
            + "$sc.Description='HachiMic 哈基麦 · 独立桌面配音客户端';"
            "$sc.Save();"
            "Write-Output ('Shortcut ready: ' + $lnk)"
        )
        self._exec(["powershell.exe", "-NoProfile", "-Command", ps])

    def _ensure_ggml_runtime(self, source: str):
        """Download and SHA-256 verify portable qwentts.cpp f7e9ad5 (Vulkan + all-SIMD CPU) binaries (~16 MB)."""
        rt = hw._check_ggml_runtime()
        if rt.get("installed") and rt.get("fast_runtime"):
            self._log(f"复用已有新版 GGML/Vulkan 高速推理引擎：{GGML_BIN_DIR}", "GGML 高速引擎已就绪", 60)
            return
        if rt.get("installed") and not rt.get("fast_runtime"):
            self._log("检测到旧版 GGML/Vulkan 推理引擎，正在自动升级至高速常驻版…", "升级 GGML/Vulkan 引擎", 50)
        TOOLS_DIR.mkdir(parents=True, exist_ok=True)
        zip_path = TOOLS_DIR / "qwentts-ggml-vulkan.zip"
        prefixes = GGML_MIRROR_PREFIXES if source == "modelscope" else ("", "https://ghfast.top/", "https://gh-proxy.com/")
        last_exc = None
        for prefix in prefixes:
            if self._cancel.is_set():
                raise InstallCancelled("安装已取消。")
            url = f"{prefix}{GGML_VULKAN_ZIP_URL}"
            label = prefix.split("/")[2] if prefix else "GitHub 官方源"
            self._log(f"正在从「{label}」下载新版 GGML/Vulkan 高速引擎（约 16 MB）…", "下载 GGML/Vulkan 引擎", 52)
            try:
                self._download(url, zip_path, timeout=90)
                digest = hashlib.sha256(zip_path.read_bytes()).hexdigest().lower()
                if digest != GGML_VULKAN_ZIP_SHA256:
                    raise RuntimeError(f"SHA-256 校验失败（{digest[:12]}）")
                staging = TOOLS_DIR / "qwentts-ggml-staging"
                shutil.rmtree(staging, ignore_errors=True)
                with zipfile.ZipFile(zip_path, "r") as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        parts = Path(info.filename).parts
                        rel = Path(*parts[1:]) if len(parts) > 1 else Path(parts[0])
                        if ".." in rel.parts or rel.is_absolute():
                            continue
                        dest = staging / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(info, "r") as src_f, open(dest, "wb") as dst_f:
                            shutil.copyfileobj(src_f, dst_f, 1024 * 128)
                try:
                    from . import ggml_engine
                    ggml_engine.shutdown_all_ggml_servers()
                except Exception:
                    pass
                shutil.rmtree(GGML_BIN_DIR, ignore_errors=True)
                staging.replace(GGML_BIN_DIR)
                if hw._check_ggml_runtime().get("fast_runtime"):
                    self._log("新版 GGML/Vulkan 高速推理引擎下载并校验通过！", "GGML 引擎就绪", 64)
                    return
                raise RuntimeError("解压后缺少新版引擎文件")
            except InstallCancelled:
                raise
            except Exception as exc:
                last_exc = exc
                self._log(f"「{label}」下载失败（{exc}），尝试下一线路…")
            finally:
                zip_path.unlink(missing_ok=True)
        raise RuntimeError(f"GGML/Vulkan 引擎下载失败：{last_exc}")

    def _download_resumable(self, url: str, dest: Path, label: str, base_pct: int, span_pct: int, expected_size: int):
        """Resumable HTTP Range downloader with live MB and MB/s updates."""
        part = dest.with_suffix(dest.suffix + ".part")
        existing = part.stat().st_size if part.is_file() else 0
        headers = {"User-Agent": "HachiMic-Installer/1.0"}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=45) as resp:
            status = getattr(resp, "status", 200)
            if status == 200 and existing > 0:
                existing = 0
            clen = int(resp.headers.get("Content-Length") or 0)
            total = (existing + clen) if (status == 206 and clen > 0) else (clen or expected_size)
            mode = "ab" if (status == 206 and existing > 0) else "wb"
            done = existing
            t0 = time.monotonic()
            last_ui = t0
            start_bytes = done
            with open(part, mode) as f:
                while True:
                    if self._cancel.is_set():
                        raise InstallCancelled("安装已取消。")
                    chunk = resp.read(512 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    now = time.monotonic()
                    if now - last_ui >= 0.6:
                        dt = max(0.1, now - t0)
                        spd = (done - start_bytes) / dt / (1024 * 1024)
                        ratio = min(0.99, done / max(1, total))
                        pct = base_pct + int(ratio * span_pct)
                        stage = f"下载 {label} · {done/1024**2:.1f} / {total/1024**2:.1f} MB · {spd:.1f} MB/s"
                        with self._lock:
                            if self.state["status"] == "running":
                                self.state["stage"] = stage
                                self.state["percent"] = max(self.state["percent"], pct)
                        last_ui = now
        if total and part.stat().st_size < int(total * 0.98):
            raise RuntimeError(f"{dest.name} 下载不完整（{part.stat().st_size} / {total} 字节）")
        os.replace(part, dest)

    def _ensure_gguf_model(self, spec: dict, source: str) -> Path:
        """Download Qwen3-TTS 0.6B Base Q8_0 GGUF talker + 12Hz tokenizer (~1.22 GB total)."""
        model_dir = MODELS_DIR / spec["model_dir_name"]
        if hw._check_gguf_model(spec["model_dir_name"]).get("installed"):
            self._log(f"GGUF 量化模型 {spec['model_dir_name']} 已完整存在，跳过下载。", "复用已有 GGUF 模型", 86)
            return model_dir

        model_dir.mkdir(parents=True, exist_ok=True)
        hosts = (
            (("国内高速镜像（hf-mirror）", "https://hf-mirror.com"), ("HuggingFace 官方源", "https://huggingface.co"))
            if source == "modelscope"
            else (("HuggingFace 官方源", "https://huggingface.co"), ("国内高速镜像（hf-mirror）", "https://hf-mirror.com"))
        )

        # Two files: tokenizer (278 MB: 66%->72%), talker (947 MB: 72%->86%)
        bands = ((66, 6, "语音编解码器 Q8"), (72, 14, "Qwen3-TTS 0.6B Q8"))
        for (fname, approx_bytes), (bp, sp, label) in zip(GGUF_06_FILES, bands):
            dest = model_dir / fname
            if dest.is_file() and dest.stat().st_size > int(approx_bytes * 0.85):
                self._log(f"已存在：{fname}，跳过重复下载。", f"{label} 已就绪", bp + sp)
                continue
            last_exc = None
            for host_label, host in hosts:
                if self._cancel.is_set():
                    raise InstallCancelled("安装已取消。")
                url = f"{host}/{GGUF_REPO}/resolve/main/{fname}"
                self._log(f"正在从「{host_label}」下载 {fname}（支持断点续传）…", f"下载 {label}", bp)
                try:
                    self._download_resumable(url, dest, label, bp, sp, approx_bytes)
                    last_exc = None
                    break
                except InstallCancelled:
                    raise
                except Exception as exc:
                    last_exc = exc
                    self._log(f"「{host_label}」下载 {fname} 失败（{exc}），自动切换备用源…")
            if last_exc is not None:
                raise RuntimeError(f"下载 {fname} 失败：{last_exc}")

        if not hw._check_gguf_model(spec["model_dir_name"]).get("installed"):
            raise RuntimeError("GGUF 模型文件校验不完整，请重试。")
        self._log("GGUF Q8 量化模型下载并校验完成！", "GGUF 模型就绪", 86)
        return model_dir

    def _run(self, profile: str, source: str, create_shortcut: bool, diag: dict, on_done):
        try:
            spec = hw.get_profile_spec(profile)
            if spec is None:
                raise RuntimeError(f"不支持的安装方案：{profile}")
            self._log(f"开始配置方案：{spec['name']}（下载源：{source}）", "准备安装", 5)
            self._ensure_vcredist()
            self._ensure_uv()
            self._ensure_venv(spec, diag, source=source)
            if spec.get("engine") == "ggml":
                self._ensure_ggml_runtime(source)
                model_dir = self._ensure_gguf_model(spec, source)
            else:
                model_dir = self._ensure_model(spec, source)
            self._configure_hachimic(spec, model_dir)
            if create_shortcut:
                self._create_desktop_shortcut()
            with self._lock:
                self.state["status"] = "done"
                self.state["percent"] = 100
                self.state["stage"] = "全部配置完成！可直接使用客户端配音"
                self.state["finished_at"] = int(time.time())
            self._log("全部环境与模型已配置完成！", "配置完成", 100)
            if callable(on_done):
                try:
                    on_done(spec, model_dir)
                except Exception:
                    pass
        except Exception as exc:
            cancelled = isinstance(exc, InstallCancelled) or self._cancel.is_set()
            with self._lock:
                self.state["status"] = "error"
                self.state["error"] = "安装已取消，下次可断点续传。" if cancelled else str(exc)
                self.state["stage"] = "已取消" if cancelled else "配置中断"
                self.state["finished_at"] = int(time.time())
            self._log(f"错误：{exc}")


GLOBAL_RUNNER = SetupRunner()


class AsrInstaller:
    """One-click installer for SenseVoice INT8 (sherpa-onnx + 228 MB verified ONNX model)."""

    REPO = "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
    HOSTS = (
        ("国内高速镜像（hf-mirror）", "https://hf-mirror.com"),
        ("HuggingFace 官方源", "https://huggingface.co"),
    )

    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self.state = {
            "status": "idle",  # idle | running | done | error
            "percent": 0,
            "stage": "准备就绪",
            "error": "",
            "logs": [],
        }

    def snapshot(self):
        with self._lock:
            return {**self.state, "logs": list(self.state["logs"][-60:])}

    def _log(self, msg: str, stage: str = None, percent: int = None):
        ts = time.strftime("%H:%M:%S")
        with self._lock:
            self.state["logs"].append(f"[{ts}] {msg}")
            if len(self.state["logs"]) > 150:
                self.state["logs"] = self.state["logs"][-100:]
            if stage is not None:
                self.state["stage"] = stage
            if percent is not None:
                self.state["percent"] = max(0, min(100, int(percent)))

    def start(self, on_done=None):
        with self._lock:
            if self.state["status"] == "running":
                return self.snapshot()
            self.state = {
                "status": "running",
                "percent": 3,
                "stage": "正在准备安装 SenseVoice 听写组件…",
                "error": "",
                "logs": [],
            }
        self._thread = threading.Thread(target=self._run, args=(on_done,), daemon=True, name="asr-installer")
        self._thread.start()
        return self.snapshot()

    def _install_sherpa(self, py_exe: Path):
        kwargs = {"capture_output": True, "text": True, "timeout": 15}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        chk = subprocess.run([str(py_exe), "-c", "import sherpa_onnx"], **kwargs)
        if chk.returncode == 0:
            self._log("sherpa-onnx 依赖已就绪，跳过安装。", "检查听写引擎依赖", 15)
            return
        self._log("正在安装听写推理依赖 sherpa-onnx（约 18 MB）…", "安装 sherpa-onnx 依赖", 10)
        env = os.environ.copy()
        env["UV_CACHE_DIR"] = str(TOOLS_DIR / "uv-cache")
        last_err = ""
        mirrors = ["https://pypi.tuna.tsinghua.edu.cn/simple", "https://mirrors.aliyun.com/pypi/simple", ""]
        for mirror in mirrors:
            cmd = [str(UV_EXE), "pip", "install", "--python", str(py_exe), "sherpa-onnx"]
            if mirror:
                cmd += ["--index-url", mirror]
            res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=180,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0)
            if res.returncode == 0:
                self._log("sherpa-onnx 安装完成。", "依赖安装完成", 22)
                return
            last_err = (res.stderr or res.stdout or "").strip()[-240:]
            self._log(f"切换镜像重试 sherpa-onnx…")
        raise RuntimeError(f"安装 sherpa-onnx 失败：{last_err}")

    def _download_verified(self, rel: str, spec: dict, dest: Path, base_pct: int, span_pct: int):
        expected_size = int(spec["size"])
        expected_sha = str(spec["sha256"]).lower()
        if dest.is_file() and dest.stat().st_size == expected_size:
            h = hashlib.sha256()
            with open(dest, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            if h.hexdigest() == expected_sha:
                self._log(f"{rel} 已存在且校验通过，跳过下载。")
                return

        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        last_exc = None
        for label, host in self.HOSTS:
            url = f"{host}/{self.REPO}/resolve/main/{rel}"
            self._log(f"正在通过「{label}」下载 {rel}（{expected_size / (1024*1024):.1f} MB）…")
            try:
                existing = part.stat().st_size if part.is_file() else 0
                if existing > expected_size:
                    part.unlink(missing_ok=True)
                    existing = 0
                headers = {"User-Agent": "HachiMic-Desktop/1.0"}
                if existing > 0:
                    headers["Range"] = f"bytes={existing}-"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=60) as resp:
                    mode = "ab" if (existing > 0 and resp.status == 206) else "wb"
                    done = existing if mode == "ab" else 0
                    t0 = time.monotonic()
                    bytes_since = 0
                    with open(part, mode) as out:
                        while True:
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                            done += len(chunk)
                            bytes_since += len(chunk)
                            now = time.monotonic()
                            if now - t0 >= 0.45:
                                spd = bytes_since / (now - t0) / (1024 * 1024)
                                pct = base_pct + int(min(1.0, done / expected_size) * span_pct)
                                stage = f"下载 {rel} · {done/(1024*1024):.1f} / {expected_size/(1024*1024):.1f} MB · {spd:.1f} MB/s"
                                with self._lock:
                                    self.state["stage"] = stage
                                    self.state["percent"] = max(self.state["percent"], pct)
                                t0 = now
                                bytes_since = 0
                # Verify size & SHA-256
                self._log(f"正在校验 {rel} 完整性…", f"校验 {rel}", base_pct + span_pct)
                if part.stat().st_size != expected_size:
                    raise RuntimeError(f"文件大小不匹配（{part.stat().st_size} != {expected_size}）")
                h = hashlib.sha256()
                with open(part, "rb") as f:
                    for chunk in iter(lambda: f.read(1024 * 1024), b""):
                        h.update(chunk)
                if h.hexdigest() != expected_sha:
                    part.unlink(missing_ok=True)
                    raise RuntimeError("SHA-256 校验未通过")
                os.replace(part, dest)
                self._log(f"{rel} 下载并校验通过。")
                return
            except Exception as exc:
                last_exc = exc
                self._log(f"「{label}」下载失败（{exc}），切换备用源重试…")
        raise RuntimeError(f"下载 {rel} 失败：{last_exc}")

    def _run(self, on_done):
        try:
            py_exe = VENV_DIR / "Scripts" / "python.exe"
            if not py_exe.is_file() or not UV_EXE.is_file():
                raise RuntimeError("请先点击顶部「✦ 硬件体检」完成基础配音环境配置。")
            self._install_sherpa(py_exe)
            manifest = json.loads((HACHI_DIR / "studio" / "models.json").read_text(encoding="utf-8"))
            asr_specs = manifest["asr"]
            asr_dir = MODELS_DIR / "SenseVoiceSmall-int8"
            self._download_verified("tokens.txt", asr_specs["tokens.txt"], asr_dir / "tokens.txt", 24, 4)
            self._download_verified("model.int8.onnx", asr_specs["model.int8.onnx"], asr_dir / "model.int8.onnx", 28, 67)

            cfg_path = VOICE_HOME / "settings.json"
            cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
            cfg["asr"] = str(asr_dir)
            cfg["with_asr"] = True
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

            if callable(on_done):
                on_done(asr_dir)
            with self._lock:
                self.state["status"] = "done"
                self.state["percent"] = 100
                self.state["stage"] = "SenseVoice 听写组件已安装并启用！"
            self._log("SenseVoice 听写与读音核对组件已就绪！", "安装完成", 100)
        except Exception as exc:
            with self._lock:
                self.state["status"] = "error"
                self.state["error"] = str(exc)
                self.state["stage"] = "安装失败"
            self._log(f"错误：{exc}")


ASR_INSTALLER = AsrInstaller()

"""Hardware & environment diagnostics for HachiMic Desktop Client.

Pure Python standard-library module so it runs on any fresh Windows machine
before PyTorch or heavy dependencies are installed.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
HACHI_DIR = BASE_DIR / "HachiMic"
VOICE_HOME = BASE_DIR / "hachimic-home"
MODELS_DIR = BASE_DIR / "models"
VENV_DIR = BASE_DIR / "venv-qwen"

PROFILE_SPECS = [
    {
        "id": "cuda-06",
        "engine": "torch",
        "name": "均衡推荐版 · NVIDIA GPU · Qwen3-TTS 0.6B",
        "short": "均衡推荐版（CUDA 0.6B）",
        "model_label": "Qwen3-TTS 0.6B",
        "model_id": "Qwen3-TTS-12Hz-0.6B-Base",
        "device": "cuda",
        "model_key": "tts06",
        "model_dir_name": "Qwen3-TTS-0.6B-Base",
        "hf_repo": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        "ms_repo": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        "download_gb": 5.6,
        "model_gb": 2.9,
        "disk_need_gb": 10.0,
        "min_vram_gb": 4.8,
        "min_ram_gb": 8.0,
        "desc": "大多数 N 卡电脑首选！显存占用低（峰值约 3.5 GB），短句约 3~5 秒出声，兼顾音质与速度（需 ≥6 GB NVIDIA 显存）。",
    },
    {
        "id": "cuda-17",
        "engine": "torch",
        "name": "旗舰高音质版 · NVIDIA GPU · Qwen3-TTS 1.7B",
        "short": "旗舰高音质版（CUDA 1.7B）",
        "model_label": "Qwen3-TTS 1.7B",
        "model_id": "Qwen3-TTS-12Hz-1.7B-Base",
        "device": "cuda",
        "model_key": "tts",
        "model_dir_name": "Qwen3-TTS-1.7B-Base",
        "hf_repo": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        "ms_repo": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        "download_gb": 7.6,
        "model_gb": 4.5,
        "disk_need_gb": 13.0,
        "min_vram_gb": 7.5,
        "min_ram_gb": 12.0,
        "desc": "音色与语气细节最丰富，适合 RTX 3060 12G / 3070 / 4060+ 等 8 GB 及以上高配 NVIDIA 显卡。",
    },
    {
        "id": "vulkan-06",
        "engine": "ggml",
        "name": "A卡 / 核显加速版 · Vulkan · Qwen3-TTS 0.6B Q8",
        "short": "A卡 / 核显加速版（Vulkan 0.6B Q8）",
        "model_label": "Qwen3-TTS 0.6B Q8",
        "model_id": "Qwen3-TTS-12Hz-0.6B-Base (GGUF Q8_0)",
        "device": "vulkan",
        "model_key": "gguf06",
        "model_dir_name": "Qwen3-TTS-0.6B-GGUF-Q8",
        "hf_repo": "Serveurperso/Qwen3-TTS-GGUF",
        "ms_repo": "Serveurperso/Qwen3-TTS-GGUF",
        "download_gb": 1.3,
        "model_gb": 1.25,
        "disk_need_gb": 3.0,
        "min_vram_gb": 2.0,
        "min_ram_gb": 6.0,
        "desc": "AMD 独显/核显、Intel 核显/锐炫及各类 Vulkan 显卡通用！免装 PyTorch，仅 1.3 GB，短句约 1~4 秒出声，音色几乎无损。",
    },
    {
        "id": "ggml-cpu-06",
        "engine": "ggml",
        "name": "轻薄本极速版 · GGML CPU · Qwen3-TTS 0.6B Q8",
        "short": "轻薄本极速版（GGML CPU 0.6B Q8）",
        "model_label": "Qwen3-TTS 0.6B Q8",
        "model_id": "Qwen3-TTS-12Hz-0.6B-Base (GGUF Q8_0)",
        "device": "ggml-cpu",
        "model_key": "gguf06",
        "model_dir_name": "Qwen3-TTS-0.6B-GGUF-Q8",
        "hf_repo": "Serveurperso/Qwen3-TTS-GGUF",
        "ms_repo": "Serveurperso/Qwen3-TTS-GGUF",
        "download_gb": 1.3,
        "model_gb": 1.25,
        "disk_need_gb": 3.0,
        "min_vram_gb": 0.0,
        "min_ram_gb": 6.0,
        "desc": "无需独显、免装 PyTorch！全新 C++ GGML Q8 量化引擎，比传统 PyTorch CPU 快约 5 倍、内存省一半，轻薄本离线首选。",
    },
]

# Retained for backward compatibility with existing installs configured on legacy PyTorch CPU.
LEGACY_PROFILE_SPECS = [
    {
        "id": "cpu-06",
        "engine": "torch",
        "name": "传统兼容版 · PyTorch CPU · Qwen3-TTS 0.6B",
        "short": "传统兼容版（PyTorch CPU 0.6B）",
        "model_label": "Qwen3-TTS 0.6B",
        "model_id": "Qwen3-TTS-12Hz-0.6B-Base",
        "device": "cpu",
        "model_key": "tts06",
        "model_dir_name": "Qwen3-TTS-0.6B-Base",
        "hf_repo": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        "ms_repo": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        "download_gb": 2.9,
        "model_gb": 2.9,
        "disk_need_gb": 6.0,
        "min_vram_gb": 0.0,
        "min_ram_gb": 8.0,
        "desc": "原项目传统 PyTorch CPU 方案，仅用于兼容旧配置；新用户推荐改选上方「轻薄本极速版（GGML CPU）」。",
    },
]

GGML_BIN_DIR = BASE_DIR / "tools" / "qwentts-ggml"
GGUF_TALKER_FILE = "qwen-talker-0.6b-base-Q8_0.gguf"
GGUF_CODEC_FILE = "qwen-tokenizer-12hz-Q8_0.gguf"


def get_profile_spec(profile_id: str) -> dict | None:
    for spec in (*PROFILE_SPECS, *LEGACY_PROFILE_SPECS):
        if spec["id"] == profile_id:
            return spec
    return None


def _run_quiet(cmd, timeout=8):
    try:
        kwargs = {"capture_output": True, "text": True, "timeout": timeout}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run(cmd, **kwargs)
        return res.returncode, (res.stdout or "").strip(), (res.stderr or "").strip()
    except Exception as exc:
        return -1, "", str(exc)


def _detect_os():
    ver = sys.getwindowsversion() if hasattr(sys, "getwindowsversion") else None
    is_win = sys.platform == "win32"
    arch = platform.machine().lower()
    is_64 = "64" in arch or "amd64" in arch or "x86_64" in arch
    build = ver.build if ver else 0
    label = f"Windows {'11' if build >= 22000 else '10'} (Build {build})" if is_win else platform.platform()
    return {
        "platform": sys.platform,
        "label": label,
        "build": build,
        "is_64": is_64,
        "ok": is_win and is_64,
    }


def _ram_via_ctypes() -> float:
    if sys.platform != "win32":
        return 0.0
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return round(stat.ullTotalPhys / (1024 ** 3), 1)
    except Exception:
        pass
    return 0.0


def _detect_cpu_ram():
    logical = os.cpu_count() or 2
    cpu_name = platform.processor() or "Unknown CPU"
    ram_gb = _ram_via_ctypes()
    if sys.platform == "win32":
        code, out, _ = _run_quiet([
            "powershell.exe", "-NoProfile", "-Command",
            "$c=Get-CimInstance Win32_Processor|Select-Object -First 1 Name,NumberOfCores;"
            "$m=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory;"
            "@{name=$c.Name;cores=$c.NumberOfCores;ram=[math]::Round($m/1GB,1)}|ConvertTo-Json -Compress"
        ], timeout=10)
        if code == 0 and out:
            try:
                info = json.loads(out)
                cpu_name = str(info.get("name") or cpu_name).strip()
                ram_gb = float(info.get("ram") or 0.0) or ram_gb
                physical = int(info.get("cores") or max(1, logical // 2))
                return {"name": cpu_name, "physical_cores": physical, "logical_cores": logical, "ram_gb": ram_gb}
            except Exception:
                pass
    return {"name": cpu_name, "physical_cores": max(1, logical // 2), "logical_cores": logical, "ram_gb": ram_gb}


def _nvidia_smi_path():
    found = shutil.which("nvidia-smi")
    if found:
        return found
    for base in (os.environ.get("SystemRoot", r"C:\Windows") + r"\System32",
                 os.environ.get("ProgramFiles", r"C:\Program Files") + r"\NVIDIA Corporation\NVSMI"):
        cand = Path(base) / "nvidia-smi.exe"
        if cand.is_file():
            return str(cand)
    return "nvidia-smi"


def _detect_gpus():
    nvidia = []
    code, out, _ = _run_quiet([
        _nvidia_smi_path(),
        "--query-gpu=name,compute_cap,memory.total,memory.free,driver_version",
        "--format=csv,noheader,nounits",
    ], timeout=6)
    if code == 0 and out:
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 5:
                try:
                    cc = float(parts[1])
                except ValueError:
                    cc = 0.0
                try:
                    vram_total = round(float(parts[2]) / 1024.0, 2)
                    vram_free = round(float(parts[3]) / 1024.0, 2)
                except ValueError:
                    vram_total, vram_free = 0.0, 0.0
                drv = parts[4]
                try:
                    drv_major = int(drv.split(".")[0])
                except ValueError:
                    drv_major = 0
                nvidia.append({
                    "name": parts[0],
                    "compute_cap": cc,
                    "bf16_native": cc >= 8.0,
                    "vram_total_gb": vram_total,
                    "vram_free_gb": vram_free,
                    "driver_version": drv,
                    "driver_major": drv_major,
                })

    adapters = []
    if sys.platform == "win32":
        code2, out2, _ = _run_quiet([
            "powershell.exe", "-NoProfile", "-Command",
            "Get-CimInstance Win32_VideoController|Select-Object Name|ConvertTo-Json -Compress"
        ], timeout=8)
        if code2 == 0 and out2:
            try:
                parsed = json.loads(out2)
                if isinstance(parsed, dict):
                    parsed = [parsed]
                adapters = [str(a.get("Name") or "").strip() for a in parsed if a.get("Name")]
            except Exception:
                pass
    # Multi-GPU laptops/desktops: use the NVIDIA card with the most VRAM as the primary.
    nvidia.sort(key=lambda g: g["vram_total_gb"], reverse=True)
    return {"nvidia": nvidia, "other_adapters": [a for a in adapters if "nvidia" not in a.lower()]}


def _detect_vulkan() -> dict:
    """Detect Vulkan-capable GPUs (AMD / Intel / NVIDIA) via Windows vulkan-1.dll using stdlib ctypes."""
    if sys.platform != "win32":
        return {"available": False, "devices": [], "primary": None}
    try:
        import ctypes
        vk = ctypes.WinDLL("vulkan-1.dll")
    except OSError:
        return {"available": False, "devices": [], "primary": None}

    class VkInstanceCreateInfo(ctypes.Structure):
        _fields_ = [
            ("sType", ctypes.c_uint32), ("pNext", ctypes.c_void_p),
            ("flags", ctypes.c_uint32), ("pApplicationInfo", ctypes.c_void_p),
            ("enabledLayerCount", ctypes.c_uint32), ("ppEnabledLayerNames", ctypes.c_void_p),
            ("enabledExtensionCount", ctypes.c_uint32), ("ppEnabledExtensionNames", ctypes.c_void_p),
        ]

    class VkPhysicalDeviceProperties(ctypes.Structure):
        _fields_ = [
            ("apiVersion", ctypes.c_uint32), ("driverVersion", ctypes.c_uint32),
            ("vendorID", ctypes.c_uint32), ("deviceID", ctypes.c_uint32),
            ("deviceType", ctypes.c_uint32), ("deviceName", ctypes.c_char * 256),
            ("pipelineCacheUUID", ctypes.c_uint8 * 16),
            ("_pad", ctypes.c_uint8 * 600),
        ]

    class VkMemoryType(ctypes.Structure):
        _fields_ = [("propertyFlags", ctypes.c_uint32), ("heapIndex", ctypes.c_uint32)]

    class VkMemoryHeap(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint64), ("flags", ctypes.c_uint32), ("_pad", ctypes.c_uint32)]

    class VkPhysicalDeviceMemoryProperties(ctypes.Structure):
        _fields_ = [
            ("memoryTypeCount", ctypes.c_uint32),
            ("memoryTypes", VkMemoryType * 32),
            ("memoryHeapCount", ctypes.c_uint32),
            ("memoryHeaps", VkMemoryHeap * 16),
        ]

    try:
        vk.vkCreateInstance.argtypes = [ctypes.POINTER(VkInstanceCreateInfo), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        vk.vkCreateInstance.restype = ctypes.c_int32
        vk.vkEnumeratePhysicalDevices.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
        vk.vkEnumeratePhysicalDevices.restype = ctypes.c_int32
        vk.vkGetPhysicalDeviceProperties.argtypes = [ctypes.c_void_p, ctypes.POINTER(VkPhysicalDeviceProperties)]
        vk.vkGetPhysicalDeviceMemoryProperties.argtypes = [ctypes.c_void_p, ctypes.POINTER(VkPhysicalDeviceMemoryProperties)]
        vk.vkDestroyInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        info = VkInstanceCreateInfo(sType=1)
        inst = ctypes.c_void_p()
        if vk.vkCreateInstance(ctypes.byref(info), None, ctypes.byref(inst)) != 0:
            return {"available": False, "devices": [], "primary": None}
        try:
            cnt = ctypes.c_uint32(0)
            vk.vkEnumeratePhysicalDevices(inst, ctypes.byref(cnt), None)
            if cnt.value == 0:
                return {"available": False, "devices": [], "primary": None}
            devs = (ctypes.c_void_p * cnt.value)()
            vk.vkEnumeratePhysicalDevices(inst, ctypes.byref(cnt), devs)
            type_map = {0: "other", 1: "integrated", 2: "discrete", 3: "virtual", 4: "cpu"}
            vendor_map = {0x1002: "AMD", 0x10DE: "NVIDIA", 0x8086: "Intel", 0x1414: "Microsoft"}
            out = []
            for i in range(cnt.value):
                props = VkPhysicalDeviceProperties()
                vk.vkGetPhysicalDeviceProperties(devs[i], ctypes.byref(props))
                dtype = type_map.get(props.deviceType, "other")
                if dtype == "cpu":
                    continue  # Ignore software rasterizers (e.g., llvmpipe)
                mem = VkPhysicalDeviceMemoryProperties()
                vk.vkGetPhysicalDeviceMemoryProperties(devs[i], ctypes.byref(mem))
                vram_bytes = 0
                for h_idx in range(min(mem.memoryHeapCount, 16)):
                    heap = mem.memoryHeaps[h_idx]
                    if heap.flags & 0x1:  # VK_MEMORY_HEAP_DEVICE_LOCAL_BIT
                        vram_bytes = max(vram_bytes, int(heap.size))
                api = props.apiVersion
                out.append({
                    "index": i,
                    "name": props.deviceName.decode("utf-8", errors="replace").strip(),
                    "type": dtype,
                    "vendor": vendor_map.get(props.vendorID, "Other"),
                    "vram_gb": round(vram_bytes / (1024 ** 3), 1) if vram_bytes else 0.0,
                    "api": f"{(api >> 22) & 0x7f}.{(api >> 12) & 0x3ff}.{api & 0xfff}",
                })
            # Prefer discrete GPUs (AMD/NVIDIA/Intel Arc) with most VRAM, then integrated GPUs.
            out.sort(key=lambda d: (1 if d["type"] == "discrete" else 0, d["vram_gb"]), reverse=True)
            return {"available": bool(out), "devices": out, "primary": out[0] if out else None}
        finally:
            vk.vkDestroyInstance(inst, None)
    except Exception:
        return {"available": False, "devices": [], "primary": None}


def _check_ggml_runtime() -> dict:
    tts_exe = GGML_BIN_DIR / "qwen-tts.exe"
    server_exe = GGML_BIN_DIR / "tts-server.exe"
    codec_exe = GGML_BIN_DIR / "qwen-codec.exe"
    build_info = GGML_BIN_DIR / "BUILD_INFO.txt"
    vk_dll = GGML_BIN_DIR / "ggml-vulkan.dll"
    core_dll = GGML_BIN_DIR / "ggml.dll"
    installed = tts_exe.is_file() and core_dll.is_file()
    fast_runtime = installed and server_exe.is_file() and codec_exe.is_file() and build_info.is_file()
    return {
        "installed": installed,
        "fast_runtime": fast_runtime,
        "vulkan_dll": vk_dll.is_file(),
        "path": str(tts_exe),
    }


def _check_gguf_model(model_dir_name: str = "Qwen3-TTS-0.6B-GGUF-Q8") -> dict:
    folder = MODELS_DIR / model_dir_name
    talker = folder / GGUF_TALKER_FILE
    codec = folder / GGUF_CODEC_FILE
    t_ok = talker.is_file() and talker.stat().st_size > 800 * 1024 * 1024
    c_ok = codec.is_file() and codec.stat().st_size > 200 * 1024 * 1024
    present = int(t_ok) + int(c_ok)
    return {
        "installed": t_ok and c_ok,
        "path": str(folder),
        "present_files": present,
        "total_files": 2,
    }


def _detect_webview2():
    if sys.platform != "win32":
        return {"installed": True, "version": "n/a"}
    try:
        import winreg
        subkeys = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        ]
        for hive, path in subkeys:
            try:
                with winreg.OpenKey(hive, path) as key:
                    val, _ = winreg.QueryValueEx(key, "pv")
                    if val and str(val) != "0.0.0.0":
                        return {"installed": True, "version": str(val)}
            except OSError:
                continue
    except Exception:
        pass
    return {"installed": False, "version": ""}


def _detect_vcredist():
    """Check Microsoft Visual C++ 2015-2022 x64 runtime (required by PyTorch & onnxruntime)."""
    if sys.platform != "win32":
        return {"installed": True, "version": "n/a"}
    sys32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    dlls_ok = all((sys32 / name).is_file() for name in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"))
    version = ""
    try:
        import winreg
        for hive, path in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"),
        ):
            try:
                with winreg.OpenKey(hive, path) as key:
                    installed, _ = winreg.QueryValueEx(key, "Installed")
                    if installed:
                        try:
                            version = str(winreg.QueryValueEx(key, "Version")[0])
                        except OSError:
                            version = "14.x"
                        break
            except OSError:
                continue
    except Exception:
        pass
    return {"installed": bool(dlls_ok), "version": version or ("已就绪" if dlls_ok else "")}


def _detect_ffmpeg():
    found = shutil.which("ffmpeg")
    if found:
        return {"installed": True, "path": found}
    # Check common WinGet / bundled locations
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        BASE_DIR / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
        BASE_DIR / "tools" / "ffmpeg" / "ffmpeg.exe",
    ]
    if local_app:
        wg = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if wg.is_dir():
            for hit in wg.glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe"):
                candidates.append(hit)
    for p in candidates:
        if p.is_file():
            return {"installed": True, "path": str(p)}
    return {"installed": False, "path": ""}


def _check_model_dir(model_dir_name: str, model_key: str) -> dict:
    folder = MODELS_DIR / model_dir_name
    manifest_file = HACHI_DIR / "studio" / "models.json"
    if not folder.is_dir():
        return {"installed": False, "path": str(folder), "present_files": 0, "total_files": 0}
    if manifest_file.is_file():
        try:
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            specs = manifest.get(model_key, {})
            total = len(specs)
            present = sum(
                1 for rel, spec in specs.items()
                if (folder / rel).is_file() and (folder / rel).stat().st_size == spec["size"]
            )
            return {
                "installed": total > 0 and present == total,
                "path": str(folder),
                "present_files": present,
                "total_files": total,
            }
        except Exception:
            pass
    has_weights = (folder / "model.safetensors").is_file() and (folder / "config.json").is_file()
    return {"installed": has_weights, "path": str(folder), "present_files": 1 if has_weights else 0, "total_files": 1}


def _check_runtime_env():
    py_exe = VENV_DIR / "Scripts" / "python.exe"
    if not py_exe.is_file():
        return {"installed": False, "python": str(py_exe), "torch": "", "cuda_ready": False, "qwen_tts": False, "pywebview": False}
    code, out, _ = _run_quiet([
        str(py_exe), "-c",
        "import json, importlib.util as u;"
        "info={'torch':'','cuda_ready':False,'qwen_tts':bool(u.find_spec('qwen_tts')),'pywebview':bool(u.find_spec('webview'))};"
        "\ntry:\n import torch; info['torch']=torch.__version__; info['cuda_ready']=bool(torch.cuda.is_available())\nexcept Exception: pass\n"
        "print(json.dumps(info))"
    ], timeout=12)
    if code == 0 and out:
        try:
            d = json.loads(out.splitlines()[-1])
            return {"installed": bool(d.get("torch")) and bool(d.get("qwen_tts")), "python": str(py_exe), **d}
        except Exception:
            pass
    return {"installed": False, "python": str(py_exe), "torch": "", "cuda_ready": False, "qwen_tts": False, "pywebview": False}


def _probe_mirrors():
    import time as _t
    import urllib.error
    results = {}
    for key, url in [("modelscope", "https://www.modelscope.cn"), ("huggingface", "https://huggingface.co")]:
        s = _t.monotonic()
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "HachiMic-Installer/1.0"})
            with urllib.request.urlopen(req, timeout=4) as r:
                results[key] = {"reachable": r.status < 500, "ms": round((_t.monotonic() - s) * 1000)}
        except urllib.error.HTTPError as exc:
            # 403/405 on HEAD still proves the host is reachable.
            results[key] = {"reachable": exc.code < 500, "ms": round((_t.monotonic() - s) * 1000)}
        except Exception:
            results[key] = {"reachable": False, "ms": 9999}
    best = "modelscope" if results["modelscope"]["reachable"] and (
        not results["huggingface"]["reachable"] or results["modelscope"]["ms"] <= results["huggingface"]["ms"] + 300
    ) else ("huggingface" if results["huggingface"]["reachable"] else "modelscope")
    return {"mirrors": results, "recommended_source": best}


# PyTorch wheel matrix (Windows driver minimums from NVIDIA CUDA release notes):
#   cu128 + torch 2.7.1 : driver >= 570  (required for RTX 50 / Blackwell, compute 12.x)
#   cu124 + torch 2.6.0 : driver >= 551  (Maxwell 5.0 .. Ada 8.9)
#   cu118 + torch 2.6.0 : driver >= 522  (older drivers, still Maxwell+)
# Note: there is NO cu121 build of torch 2.6.0, so cu121 must never be chosen with the 2.6.0 pin.
TORCH_MATRIX = {
    "cu128": {"torch": "2.7.1", "torchaudio": "2.7.1"},
    "cu124": {"torch": "2.6.0", "torchaudio": "2.6.0"},
    "cu118": {"torch": "2.6.0", "torchaudio": "2.6.0"},
    "cpu": {"torch": "2.6.0", "torchaudio": "2.6.0"},
}


def choose_pytorch_index(gpu: dict | None) -> str:
    if not gpu:
        return "cpu"
    drv = gpu.get("driver_major", 0)
    cc = gpu.get("compute_cap", 0.0) or 0.0
    if cc and cc < 5.0:
        return "cpu"  # Kepler and older: no kernels in current PyTorch wheels
    if cc >= 10.0:
        return "cu128" if drv >= 570 else "cpu"  # Blackwell needs CUDA 12.8 kernels
    if drv >= 551:
        return "cu124"
    if drv >= 522:
        return "cu118"
    return "cpu"


def min_driver_hint(gpu: dict | None) -> str:
    if gpu and (gpu.get("compute_cap") or 0) >= 10.0:
        return "570"
    return "522"


def run_diagnostics(check_network: bool = False) -> dict:
    os_info = _detect_os()
    cpu_ram = _detect_cpu_ram()
    gpu_info = _detect_gpus()
    disk = shutil.disk_usage(str(BASE_DIR if BASE_DIR.exists() else Path.home()))
    disk_free_gb = round(disk.free / (1024 ** 3), 1)
    disk_total_gb = round(disk.total / (1024 ** 3), 1)
    wv2 = _detect_webview2()
    vc = _detect_vcredist()
    ffmpeg = _detect_ffmpeg()
    vulkan_info = _detect_vulkan()
    ggml_rt = _check_ggml_runtime()
    env_info = _check_runtime_env()
    models_state = {
        "tts06": _check_model_dir("Qwen3-TTS-0.6B-Base", "tts06"),
        "tts": _check_model_dir("Qwen3-TTS-1.7B-Base", "tts"),
        "gguf06": _check_gguf_model("Qwen3-TTS-0.6B-GGUF-Q8"),
    }
    net = _probe_mirrors() if check_network else {"mirrors": {}, "recommended_source": "modelscope"}

    primary_gpu = gpu_info["nvidia"][0] if gpu_info["nvidia"] else None
    primary_vk = vulkan_info.get("primary")
    ram_gb = cpu_ram["ram_gb"]

    # Determine overall compatibility verdict & recommended profile
    warnings = []
    if not os_info["ok"]:
        warnings.append("当前系统不是 64 位 Windows，部分一键安装组件可能受限。")
    if ram_gb and ram_gb < 8.0:
        warnings.append(f"系统内存仅 {ram_gb} GB（建议 ≥ 8 GB），加载模型时请先关闭多余浏览器标签。")
    if disk_free_gb < 4.0 and not models_state["gguf06"]["installed"]:
        warnings.append(f"当前盘剩余空间仅 {disk_free_gb} GB（量化版需 ≥ 3 GB，CUDA 版需 ≥ 10 GB）。")
    elif disk_free_gb < 10.0 and primary_gpu:
        warnings.append(f"当前盘剩余空间仅 {disk_free_gb} GB（CUDA 版建议预留 ≥ 10 GB；若空间偏紧可选仅需 3 GB 的 Vulkan 量化版）。")
    if not wv2["installed"]:
        warnings.append("未检测到 Microsoft WebView2 Runtime，独立客户端窗口需要安装微软 WebView2。")
    if not vc["installed"]:
        warnings.append("未检测到 Microsoft VC++ 2015-2022 运行库，一键配置时将自动补装。")
    if not ffmpeg["installed"]:
        warnings.append("未检测到 FFmpeg（0.7×~1.5× 变速与 MP3 导出需要），一键配置时将自动补装便携版。")

    pytorch_index = choose_pytorch_index(primary_gpu)
    if primary_gpu and pytorch_index == "cpu":
        if (primary_gpu.get("compute_cap") or 0) and primary_gpu["compute_cap"] < 5.0:
            warnings.append(f"检测到 {primary_gpu['name']}（算力 {primary_gpu['compute_cap']}），架构较老已不被当前 PyTorch 支持，可改用 Vulkan 或 GGML CPU 方案。")
        else:
            warnings.append(f"检测到 {primary_gpu['name']}，但显卡驱动版本 ({primary_gpu['driver_version']}) 偏旧（升级至 ≥ {min_driver_hint(primary_gpu)} 可启用 CUDA，或直接选用 Vulkan 加速版）。")

    any_model_ready = models_state["tts06"]["installed"] or models_state["tts"]["installed"] or models_state["gguf06"]["installed"]
    if (ram_gb and ram_gb < 5.5) or (disk_free_gb < 3.0 and not any_model_ready):
        verdict = "insufficient"
        recommended_profile = "ggml-cpu-06"
        headline = "当前设备资源偏紧张，建议先清理磁盘或释放内存"
        eta_hint = "空间或内存低于最低建议门槛，安装前请先预留至少 3~6 GB 磁盘空间。"
    elif primary_gpu and pytorch_index != "cpu" and primary_gpu["vram_total_gb"] >= 7.5:
        verdict = "excellent" if primary_gpu["bf16_native"] else "good"
        recommended_profile = "cuda-17" if primary_gpu["vram_total_gb"] >= 7.8 else "cuda-06"
        if primary_gpu["bf16_native"]:
            headline = f"配置优秀！{primary_gpu['name']} ({primary_gpu['vram_total_gb']} GB) 支持全速 BF16 加速"
            eta_hint = "预计短句生成 2~5 秒，0.6B 与 1.7B 旗舰模型均可流畅运行。"
        else:
            headline = f"配置良好！{primary_gpu['name']} ({primary_gpu['vram_total_gb']} GB) 可稳跑高精度 GPU 模式"
            eta_hint = "显卡不支持原生 BF16，已自动兼容稳定模式（也可任选仅 1.3 GB 的 Vulkan Q8 量化版提速）。"
    elif primary_gpu and pytorch_index != "cpu" and primary_gpu["vram_total_gb"] >= 4.8:
        if primary_gpu["bf16_native"]:
            verdict = "good"
            recommended_profile = "cuda-06"
            headline = f"完全可流畅运行！{primary_gpu['name']} ({primary_gpu['vram_total_gb']} GB) 支持 CUDA 0.6B 极速模式"
            eta_hint = "支持原生 BF16 加速，预计短句配音仅 2~4 秒；1.7B 显存较紧，推荐 0.6B。"
        else:
            verdict = "compatible"
            recommended_profile = "cuda-06"
            headline = f"可以稳定运行！{primary_gpu['name']} ({primary_gpu['vram_total_gb']} GB) 适配 CUDA 0.6B 稳定版"
            eta_hint = "Turing 架构无原生 BF16，默认启用 CUDA 稳定版；若追求更快响应，也可选下方 Vulkan 0.6B Q8 量化版。"
    elif primary_vk and primary_vk["type"] == "discrete":
        verdict = "good"
        recommended_profile = "vulkan-06"
        vram_str = f" ({primary_vk['vram_gb']} GB)" if primary_vk.get("vram_gb") else ""
        headline = f"已识别 {primary_vk['vendor']} 独立显卡！{primary_vk['name']}{vram_str} 支持 Vulkan 加速"
        eta_hint = "推荐使用「A卡 / 核显加速版（Vulkan 0.6B Q8）」，免装 PyTorch，短句约 1~3 秒出声，比纯 CPU 快数十倍！"
    elif primary_vk:
        verdict = "compatible"
        recommended_profile = "vulkan-06"
        headline = f"已识别支持 Vulkan 的核显：{primary_vk['name']}"
        eta_hint = "推荐使用「Vulkan 0.6B Q8」调用核显加速（仅 1.3 GB，免装 PyTorch）；如个别老核显驱动异常可一键切换 GGML CPU 版。"
    else:
        verdict = "cpu_only"
        recommended_profile = "ggml-cpu-06"
        gpu_desc = primary_gpu["name"] if primary_gpu else (", ".join(gpu_info["other_adapters"][:2]) or "核显 / 无独显")
        headline = f"推荐轻薄本极速版（GGML CPU 0.6B Q8）· 检测到 {gpu_desc}"
        eta_hint = "采用 C++ GGML Q8 量化引擎，免装 PyTorch、仅 1.3 GB，比传统 PyTorch CPU 快约 5 倍！"

    if ggml_rt["installed"] and not ggml_rt["fast_runtime"]:
        warnings.append("检测到旧版 GGML/Vulkan 推理引擎，建议点击「一键配置」升级至常驻高速版（约 16 MB，Vulkan 提速显著并改善短句电音）。")

    # Evaluate each profile individually
    profiles = []
    for spec in PROFILE_SPECS:
        p = dict(spec)
        if spec["engine"] == "ggml":
            p["installed"] = models_state["gguf06"]["installed"] and ggml_rt["fast_runtime"]
        else:
            p["installed"] = models_state[spec["model_key"]]["installed"] and env_info["installed"]
        p["recommended"] = spec["id"] == recommended_profile
        if spec["device"] == "cuda":
            if not primary_gpu or pytorch_index == "cpu":
                p["status"] = "unavailable"
                p["status_text"] = f"需 NVIDIA 显卡及 ≥{min_driver_hint(primary_gpu)} 驱动"
            elif primary_gpu["vram_total_gb"] < spec["min_vram_gb"]:
                p["status"] = "tight"
                p["status_text"] = f"显存不足（需 ≥{spec['min_vram_gb']} GB）"
            elif disk_free_gb < spec["disk_need_gb"] and not p["installed"]:
                p["status"] = "tight"
                p["status_text"] = f"磁盘建议 ≥{spec['disk_need_gb']} GB"
            else:
                p["status"] = "ready"
                p["status_text"] = "推荐安装" if p["recommended"] else "可流畅运行"
        elif spec["device"] == "vulkan":
            if not vulkan_info["available"]:
                p["status"] = "unavailable"
                p["status_text"] = "未检测到 Vulkan 显卡驱动"
            elif disk_free_gb < spec["disk_need_gb"] and not p["installed"]:
                p["status"] = "tight"
                p["status_text"] = f"磁盘建议 ≥{spec['disk_need_gb']} GB"
            else:
                p["status"] = "ready"
                p["status_text"] = "A卡/核显推荐" if p["recommended"] else "Vulkan 可用"
        else:
            if disk_free_gb < spec["disk_need_gb"] and not p["installed"]:
                p["status"] = "tight"
                p["status_text"] = f"磁盘建议 ≥{spec['disk_need_gb']} GB"
            else:
                p["status"] = "ready"
                p["status_text"] = "轻薄本推荐" if p["recommended"] else "全平台通用"
        profiles.append(p)

    # Active configured profile check
    cur_cfg_path = VOICE_HOME / "settings.json"
    cur_cfg = {}
    if cur_cfg_path.is_file():
        try:
            cur_cfg = json.loads(cur_cfg_path.read_text(encoding="utf-8"))
        except Exception:
            cur_cfg = {}

    try:
        vram_limit_gb = round(float(cur_cfg.get("vram_limit_gb", 0) or 0), 1)
    except (TypeError, ValueError):
        vram_limit_gb = 0.0

    checks = [
        {
            "label": "操作系统",
            "value": os_info["label"],
            "level": "ok" if os_info["ok"] else "warn",
            "detail": "64 位兼容" if os_info["ok"] else "建议使用 64 位 Windows 10/11",
        },
        {
            "label": "显卡与 CUDA / Vulkan",
            "value": (
                f"{primary_gpu['name']} ({primary_gpu['vram_total_gb']} GB)"
                if primary_gpu
                else (
                    f"{primary_vk['name']}" + (f" ({primary_vk['vram_gb']} GB)" if primary_vk.get("vram_gb") else "")
                    if primary_vk
                    else (gpu_info["other_adapters"][0] if gpu_info["other_adapters"] else "未检测到独立显卡")
                )
            ),
            "level": "ok" if ((primary_gpu and pytorch_index != "cpu" and primary_gpu["vram_total_gb"] >= 4.8) or (primary_vk and primary_vk["type"] == "discrete")) else "warn",
            "detail": (
                f"CUDA 算力 {primary_gpu['compute_cap']} · 驱动 {primary_gpu['driver_version']} · "
                + ("原生 BF16" if primary_gpu["bf16_native"] else "FP32 兼容")
                + (f" · Vulkan {primary_vk['api']}" if primary_vk else "")
            ) if primary_gpu else (
                f"Vulkan {primary_vk['api']} 可用（{'独立显卡' if primary_vk['type'] == 'discrete' else '核显'}）· 推荐 Vulkan 加速版"
                if primary_vk else "未检测到 Vulkan 显卡，将使用 GGML Q8 CPU 极速模式"
            ),
        },
        {
            "label": "处理器与内存",
            "value": f"{cpu_ram['physical_cores']} 核 / {ram_gb or '?'} GB RAM",
            "level": "ok" if (not ram_gb or ram_gb >= 12.0) else ("warn" if ram_gb >= 8.0 else "err"),
            "detail": cpu_ram["name"],
        },
        {
            "label": "可用磁盘空间",
            "value": f"剩余 {disk_free_gb} GB / 共 {disk_total_gb} GB",
            "level": "ok" if disk_free_gb >= 12.0 else ("warn" if disk_free_gb >= 3.5 else "err"),
            "detail": f"安装目录：{BASE_DIR}",
        },
        {
            "label": "本地推理引擎",
            "value": (
                f"PyTorch {env_info['torch']}" + (" + GGML/Vulkan" if ggml_rt["installed"] else "")
                if env_info["installed"]
                else ("GGML / Vulkan 引擎已就绪" if ggml_rt["installed"] else "尚未安装 / 不完整")
            ),
            "level": "ok" if (env_info["installed"] or ggml_rt["installed"]) else "warn",
            "detail": (
                ("CUDA 已就绪" if env_info["cuda_ready"] else "CPU 模式就绪")
                + (" · GGML 常驻高速版就绪" if ggml_rt["fast_runtime"] else (" · GGML 旧版（建议升级）" if ggml_rt["installed"] else ""))
            ) if env_info["installed"] else (
                "C++ GGML 常驻高速引擎已就绪（支持 Vulkan 显卡与高速 CPU）" if ggml_rt["fast_runtime"] else (
                    "旧版 GGML 引擎可用，建议点击「一键配置」升级至常驻高速版" if ggml_rt["installed"] else "点击下方「一键配置」自动安装"
                )
            ),
        },
        {
            "label": "Qwen3-TTS 模型",
            "value": " / ".join(
                label for key, label in (("tts06", "0.6B"), ("tts", "1.7B"), ("gguf06", "0.6B Q8 GGUF"))
                if models_state[key]["installed"]
            ) or "尚未下载",
            "level": "ok" if any_model_ready else "warn",
            "detail": f"当前方案：{cur_cfg.get('profile') or '未配置'}",
        },
        {
            "label": "系统运行库与组件",
            "value": (
                f"WebView2 {'✓' if wv2['installed'] else '✗'} · "
                f"VC++ {'✓' if vc['installed'] else '✗'} · "
                f"FFmpeg {'✓' if ffmpeg['installed'] else '待补装'}"
            ),
            "level": "ok" if (wv2["installed"] and vc["installed"] and ffmpeg["installed"]) else ("err" if not vc["installed"] else "warn"),
            "detail": (
                f"WebView2 {wv2['version'] or '需安装'}；"
                f"VC++ {vc['version'] or '缺失(将自动补装)'}；"
                f"FFmpeg {'已就绪' if ffmpeg['installed'] else '一键配置自动补装'}"
            ),
        },
    ]

    torch_ready = env_info["installed"] and (models_state["tts06"]["installed"] or models_state["tts"]["installed"])
    ggml_ready = ggml_rt["installed"] and models_state["gguf06"]["installed"]
    all_ready = torch_ready or ggml_ready
    return {
        "verdict": verdict,
        "all_ready": all_ready,
        "headline": headline,
        "eta_hint": eta_hint,
        "recommended_profile": recommended_profile,
        "recommended_source": net["recommended_source"],
        "pytorch_index": pytorch_index,
        "torch_version": TORCH_MATRIX[pytorch_index]["torch"],
        "current_profile": cur_cfg.get("profile", ""),
        "warnings": warnings,
        "checks": checks,
        "profiles": profiles,
        "os": os_info,
        "cpu_ram": cpu_ram,
        "gpu": primary_gpu,
        "vulkan": vulkan_info,
        "ggml_runtime": ggml_rt,
        "disk_free_gb": disk_free_gb,
        "env": env_info,
        "models": models_state,
        "webview2": wv2,
        "vcredist": vc,
        "ffmpeg": ffmpeg,
        "vram_limit_gb": vram_limit_gb,
        "base_dir": str(BASE_DIR),
    }


if __name__ == "__main__":
    print(json.dumps(run_diagnostics(check_network=True), ensure_ascii=False, indent=2))

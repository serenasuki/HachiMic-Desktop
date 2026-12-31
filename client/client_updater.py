"""Desktop client self-updater tracking https://github.com/serenasuki/HachiMic-Desktop.

Checks GitHub Releases of the desktop client repository, supports:
- Startup auto-check & automatic update popup prompt (`auto_prompt`)
- Optional hands-free background auto-update (`auto_apply`)
- Safe in-place update of desktop client files (`client/`, `installer/`, desktop launchers,
  and custom web theme/script/art files) with zip-slip protection, `py_compile` validation,
  automatic pre-update backup, and one-click rollback.
- Never touches user data (`hachimic-home/`), downloaded models (`models/`), Python venvs
  (`venv-qwen/`), or portable binaries (`tools/`).
"""
import json
import os
import py_compile
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
VOICE_HOME = BASE_DIR / "hachimic-home"
BACKUP_DIR = VOICE_HOME / "backups" / "client-prev"
BACKUP_META = VOICE_HOME / "backups" / "client_backup_meta.json"
STAGING_DIR = VOICE_HOME / "client_update_staging"
VERSION_FILE = VOICE_HOME / "client_version.json"

CLIENT_OWNER = "serenasuki"
CLIENT_REPO = "HachiMic-Desktop"
CLIENT_REPO_URL = f"https://github.com/{CLIENT_OWNER}/{CLIENT_REPO}"
CLIENT_API_BASE = f"https://api.github.com/repos/{CLIENT_OWNER}/{CLIENT_REPO}"

# Current shipped version of this desktop client build.
CLIENT_VERSION = "v1.2.0"

# Only these paths inside BASE_DIR belong to the desktop client wrapper and are updated
# in-place. User data, models, venvs, tools, and upstream HachiMic/studio are never touched.
CLIENT_SYNC_DIRS = (
    "client",
    "installer",
    "HachiMic/web/art/gemini",
)
CLIENT_SYNC_FILES = (
    "HachiMic/web/gemini-client.js",
    "HachiMic/web/styles/gemini-theme.css",
    "HachiMic/web/theme-boot.js",
    "launchers/start_hachimic.ps1",
    "launchers/stop_hachimic.ps1",
    "一键安装与体检.bat",
    "打开HachiMic配音工作室.bat",
    "关闭HachiMic配音工作室.bat",
    "新设备安装说明.txt",
)

MIRROR_PREFIXES = (
    "",
    "https://ghfast.top/",
    "https://gh-proxy.com/",
)

CHECK_TTL_SECONDS = 4 * 3600


def _parse_semver(tag: str) -> tuple[int, ...]:
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(tag or ""))
    if not m:
        return (0, 0, 0)
    return tuple(int(x or 0) for x in m.groups())


def _read_json(path: Path, default):
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, type(default)):
                return data
        except (OSError, ValueError):
            pass
    return default


def _write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _http_json(url: str, timeout: int = 10):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"HachiMic-Desktop/{CLIENT_VERSION}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class ClientUpdateManager:
    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._last_check = None
        self.state = {
            "status": "idle",  # idle | checking | running | done | error
            "percent": 0,
            "stage": "准备就绪",
            "error": "",
            "restart_required": False,
            "applied_version": "",
            "logs": [],
            "started_at": 0,
            "finished_at": 0,
        }

    # --- Settings & current version -----------------------------------------------------------

    def get_settings(self) -> dict:
        cfg = _read_json(VOICE_HOME / "settings.json", {})
        raw = cfg.get("client_update") if isinstance(cfg.get("client_update"), dict) else {}
        return {
            "auto_check": raw.get("auto_check", True) is not False,
            "auto_prompt": raw.get("auto_prompt", True) is not False,
            "auto_apply": bool(raw.get("auto_apply", False)),
            "skipped_version": str(raw.get("skipped_version") or "").strip(),
        }

    def update_settings(self, *, auto_check=None, auto_prompt=None, auto_apply=None, skipped_version=None) -> dict:
        cfg_path = VOICE_HOME / "settings.json"
        cfg = _read_json(cfg_path, {})
        cur = self.get_settings()
        if auto_check is not None:
            cur["auto_check"] = bool(auto_check)
        if auto_prompt is not None:
            cur["auto_prompt"] = bool(auto_prompt)
        if auto_apply is not None:
            cur["auto_apply"] = bool(auto_apply)
        if skipped_version is not None:
            cur["skipped_version"] = str(skipped_version).strip()
        cfg["client_update"] = cur
        _write_json(cfg_path, cfg)
        return cur

    def current_version(self) -> str:
        rec = _read_json(VERSION_FILE, {})
        recorded = str(rec.get("tag") or "").strip()
        if recorded and _parse_semver(recorded) > _parse_semver(CLIENT_VERSION):
            return recorded
        return CLIENT_VERSION

    def backup_info(self) -> dict:
        if not BACKUP_DIR.is_dir():
            return {"available": False}
        meta = _read_json(BACKUP_META, {})
        return {
            "available": True,
            "version": meta.get("tag", "上一版本"),
            "backed_up_at": meta.get("backed_up_at", 0),
        }

    def _log(self, msg: str, stage: str = None, percent: int = None):
        ts = time.strftime("%H:%M:%S")
        with self._lock:
            self.state["logs"].append(f"[{ts}] {msg}")
            if len(self.state["logs"]) > 200:
                self.state["logs"] = self.state["logs"][-150:]
            if stage is not None:
                self.state["stage"] = stage
            if percent is not None:
                self.state["percent"] = max(0, min(100, int(percent)))

    def snapshot(self) -> dict:
        settings = self.get_settings()
        with self._lock:
            st = {**self.state, "logs": list(self.state["logs"][-80:])}
            chk = dict(self._last_check) if isinstance(self._last_check, dict) else None
        latest = (chk or {}).get("latest_version") or ""
        upd_avail = bool((chk or {}).get("update_available"))
        skipped = settings.get("skipped_version") or ""
        should_prompt = bool(
            (st.get("restart_required"))
            or (settings["auto_prompt"] and upd_avail and latest and latest != skipped)
        )
        return {
            **st,
            "current_version": self.current_version(),
            "repo_url": CLIENT_REPO_URL,
            "settings": settings,
            "backup": self.backup_info(),
            "check": chk,
            "should_prompt": should_prompt,
        }

    def summary(self) -> dict:
        snap = self.snapshot()
        chk = snap.get("check") or {}
        return {
            "current_version": snap["current_version"],
            "latest_version": chk.get("latest_version") or snap["current_version"],
            "update_available": bool(chk.get("update_available")),
            "restart_required": bool(snap.get("restart_required")),
            "should_prompt": bool(snap.get("should_prompt")),
            "status": snap.get("status", "idle"),
            "auto_prompt": snap["settings"]["auto_prompt"],
            "auto_apply": snap["settings"]["auto_apply"],
            "repo_url": CLIENT_REPO_URL,
        }

    # --- Check GitHub Releases ----------------------------------------------------------------

    def check(self, force: bool = False) -> dict:
        with self._lock:
            cached = self._last_check
            if not force and cached and (time.time() - cached.get("checked_at", 0) < CHECK_TTL_SECONDS):
                return dict(cached)

        cur_ver = self.current_version()
        result = {
            "checked_at": int(time.time()),
            "current_version": cur_ver,
            "latest_version": cur_ver,
            "latest_title": "",
            "published_at": "",
            "release_notes": "",
            "release_url": f"{CLIENT_REPO_URL}/releases",
            "installer_url": "",
            "installer_name": "",
            "zip_url": "",
            "update_available": False,
            "error": "",
            "repo_url": CLIENT_REPO_URL,
        }

        try:
            rel = _http_json(f"{CLIENT_API_BASE}/releases/latest", timeout=10)
            tag = str(rel.get("tag_name") or "").strip()
            if not tag:
                raise RuntimeError("未找到正式发行版标签")
            installer_url = ""
            installer_name = ""
            for asset in rel.get("assets") or []:
                name = str(asset.get("name") or "")
                if name.lower().endswith(".exe"):
                    installer_name = name
                    installer_url = str(asset.get("browser_download_url") or "")
                    break
            result.update({
                "latest_version": tag,
                "latest_title": str(rel.get("name") or tag),
                "published_at": str(rel.get("published_at") or ""),
                "release_notes": str(rel.get("body") or "暂无更新说明。").strip()[:3000],
                "release_url": str(rel.get("html_url") or f"{CLIENT_REPO_URL}/releases/tag/{tag}"),
                "installer_url": installer_url,
                "installer_name": installer_name,
                "zip_url": f"{CLIENT_REPO_URL}/archive/refs/tags/{tag}.zip",
                "update_available": _parse_semver(tag) > _parse_semver(cur_ver),
            })
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                result["error"] = "GitHub API 访问频次受限，请稍后再试。"
            elif exc.code == 404:
                result["error"] = "仓库暂无已发布的正式版本。"
            else:
                result["error"] = f"检查客户端更新失败（HTTP {exc.code}）。"
        except Exception as exc:
            result["error"] = f"无法连接 GitHub 检查客户端更新：{type(exc).__name__}"

        with self._lock:
            self._last_check = dict(result)
        return result

    # --- Download, verify, backup & lossless in-place apply -----------------------------------

    def _download_zip(self, zip_url: str, dest: Path):
        last_exc = None
        for prefix in MIRROR_PREFIXES:
            url = f"{prefix}{zip_url}"
            label = prefix.split("/")[2] if prefix else "GitHub 官方源"
            self._log(f"正在通过「{label}」下载客户端更新包…", "下载客户端更新包", 20)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": f"HachiMic-Desktop/{CLIENT_VERSION}"})
                with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as fh:
                    total = int(resp.headers.get("Content-Length") or 0)
                    got = 0
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        got += len(chunk)
                        if total > 0:
                            self._log_progress(20 + int(min(1.0, got / total) * 35))
                if dest.stat().st_size < 10_000:
                    raise RuntimeError("更新包体积异常偏小")
                self._log(f"下载完成（{dest.stat().st_size / 1024:.0f} KB）。", "校验更新包", 58)
                return
            except Exception as exc:
                last_exc = exc
                self._log(f"「{label}」下载失败（{type(exc).__name__}），切换备用线路…")
        raise RuntimeError(f"所有客户端更新线路均失败：{last_exc}")

    def _log_progress(self, pct: int):
        with self._lock:
            self.state["percent"] = max(self.state["percent"], min(100, pct))

    def _extract_safe(self, zip_path: Path, dest_dir: Path) -> Path:
        shutil.rmtree(dest_dir, ignore_errors=True)
        dest_dir.mkdir(parents=True, exist_ok=True)
        root_resolved = dest_dir.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = [n for n in zf.namelist() if n and not n.endswith("/")]
            if not names:
                raise RuntimeError("更新压缩包为空。")
            top_dir = names[0].split("/")[0]
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = Path(info.filename)
                if rel.is_absolute() or ".." in rel.parts:
                    raise RuntimeError(f"检测到不安全的压缩包路径：{info.filename}")
                target = (dest_dir / rel).resolve()
                if root_resolved not in target.parents:
                    raise RuntimeError(f"压缩包路径越界：{info.filename}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 128)
        extracted = dest_dir / top_dir
        if not (extracted / "client" / "hachimic_desktop.py").is_file():
            raise RuntimeError("更新包结构异常：缺少 client/hachimic_desktop.py。")
        return extracted

    def _verify_staged(self, extracted: Path):
        self._log("正在校验新版桌面客户端 Python 语法…", "校验代码完整性", 68)
        for folder in ("client", "installer"):
            d = extracted / folder
            if not d.is_dir():
                continue
            for py_file in d.rglob("*.py"):
                try:
                    py_compile.compile(str(py_file), doraise=True)
                except py_compile.PyCompileError as exc:
                    raise RuntimeError(f"新版代码语法校验失败（{py_file.name}）：{exc}") from exc

    def _create_backup(self):
        self._log("正在备份当前桌面客户端文件（支持一键回滚）…", "备份当前客户端", 76)
        shutil.rmtree(BACKUP_DIR, ignore_errors=True)
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        for rel in CLIENT_SYNC_DIRS:
            src = BASE_DIR / rel
            if src.is_dir():
                shutil.copytree(src, BACKUP_DIR / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for rel in CLIENT_SYNC_FILES:
            src = BASE_DIR / rel
            if src.is_file():
                dst = BACKUP_DIR / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        _write_json(BACKUP_META, {
            "tag": self.current_version(),
            "backed_up_at": int(time.time()),
        })

    def _sync_from(self, source_root: Path):
        for rel in CLIENT_SYNC_DIRS:
            src = source_root / rel
            if not src.is_dir():
                continue
            dst = BASE_DIR / rel
            dst.mkdir(parents=True, exist_ok=True)
            for item in src.rglob("*"):
                if item.is_dir() or "__pycache__" in item.parts or item.suffix == ".pyc":
                    continue
                rel_sub = item.relative_to(src)
                target = dst / rel_sub
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(item, target)
                except PermissionError:
                    # e.g. locked .ico on Windows: replace via temp rename when possible
                    tmp = target.with_suffix(target.suffix + ".new")
                    shutil.copy2(item, tmp)
                    try:
                        os.replace(tmp, target)
                    except OSError:
                        tmp.unlink(missing_ok=True)
        for rel in CLIENT_SYNC_FILES:
            src = source_root / rel
            if not src.is_file():
                continue
            dst = BASE_DIR / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def start_update(self) -> dict:
        with self._lock:
            if self.state["status"] == "running":
                return self.snapshot()
            self.state = {
                "status": "running",
                "percent": 5,
                "stage": "正在检查客户端最新版本…",
                "error": "",
                "restart_required": False,
                "applied_version": "",
                "logs": [],
                "started_at": int(time.time()),
                "finished_at": 0,
            }
        self._thread = threading.Thread(target=self._run_update, daemon=True, name="client-updater")
        self._thread.start()
        return self.snapshot()

    def _run_update(self):
        zip_path = VOICE_HOME / "client_update_download.zip"
        try:
            chk = self.check(force=True)
            if chk.get("error"):
                raise RuntimeError(chk["error"])
            if not chk.get("zip_url"):
                raise RuntimeError("未获取到有效的客户端更新包地址。")

            target_tag = chk["latest_version"]
            self._log(f"目标客户端版本：{target_tag}（当前：{self.current_version()}）", f"准备更新到 {target_tag}", 12)
            VOICE_HOME.mkdir(parents=True, exist_ok=True)
            self._download_zip(chk["zip_url"], zip_path)
            extracted = self._extract_safe(zip_path, STAGING_DIR)
            self._verify_staged(extracted)
            self._create_backup()

            self._log("正在无损应用新版客户端文件（保留全部个人数据、模型与音色）…", "应用客户端更新", 86)
            self._sync_from(extracted)
            _write_json(VERSION_FILE, {
                "tag": target_tag,
                "updated_at": int(time.time()),
            })
            # Clear skipped_version once updated
            self.update_settings(skipped_version="")

            with self._lock:
                self.state["status"] = "done"
                self.state["percent"] = 100
                self.state["stage"] = f"客户端本体已更新至 {target_tag}！点击「立即重启」生效"
                self.state["restart_required"] = True
                self.state["applied_version"] = target_tag
                self.state["finished_at"] = int(time.time())
                if isinstance(self._last_check, dict):
                    self._last_check["current_version"] = target_tag
                    self._last_check["update_available"] = False
            self._log(f"客户端本体已无损更新至 {target_tag}，重启即可生效！", None, 100)
        except Exception as exc:
            with self._lock:
                self.state["status"] = "error"
                self.state["error"] = str(exc)
                self.state["stage"] = "客户端更新中断（未破坏现有程序）"
                self.state["finished_at"] = int(time.time())
            self._log(f"错误：{exc}")
        finally:
            zip_path.unlink(missing_ok=True)
            shutil.rmtree(STAGING_DIR, ignore_errors=True)

    def rollback(self) -> dict:
        with self._lock:
            if self.state["status"] == "running":
                raise RuntimeError("正在执行更新，请稍后再试。")
        if not BACKUP_DIR.is_dir():
            raise RuntimeError("暂无可回滚的客户端旧版本备份。")
        meta = _read_json(BACKUP_META, {})
        prev_tag = str(meta.get("tag") or CLIENT_VERSION)
        self._sync_from(BACKUP_DIR)
        _write_json(VERSION_FILE, {"tag": prev_tag, "updated_at": int(time.time())})
        with self._lock:
            self.state.update({
                "status": "done",
                "percent": 100,
                "stage": f"已回滚客户端至 {prev_tag}，请重启生效",
                "error": "",
                "restart_required": True,
                "applied_version": prev_tag,
                "finished_at": int(time.time()),
            })
        return self.snapshot()

    def start_background_check(self):
        """Called once on desktop startup: check GitHub release & optionally auto-apply."""
        def _bg():
            time.sleep(3.5)
            settings = self.get_settings()
            if not settings["auto_check"] and not settings["auto_prompt"] and not settings["auto_apply"]:
                return
            chk = self.check(force=True)
            if chk.get("update_available") and settings["auto_apply"]:
                self.start_update()

        threading.Thread(target=_bg, daemon=True, name="client-update-bg").start()


CLIENT_UPDATER = ClientUpdateManager()

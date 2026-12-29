"""Upstream auto-updater for HachiMic Desktop Client.

Tracks https://github.com/Hajimi0721owo/HachiMic (official Releases or main branch),
downloads & verifies upstream archives with China-friendly mirror fallbacks, preserves all
custom desktop assets & user data (`hachimic-home`, `models`, `venv-qwen`, `client`),
creates an automatic pre-update backup, and supports one-click rollback.
"""
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
HACHI_DIR = BASE_DIR / "HachiMic"
VOICE_HOME = BASE_DIR / "hachimic-home"
VENV_DIR = BASE_DIR / "venv-qwen"
UV_EXE = BASE_DIR / "tools" / "uv" / "uv.exe"
VERSION_FILE = VOICE_HOME / "upstream_version.json"
BACKUP_DIR = VOICE_HOME / "backups" / "HachiMic-prev"
BACKUP_META = VOICE_HOME / "backups" / "backup_meta.json"
STAGING_DIR = VOICE_HOME / "update_staging"

UPSTREAM_OWNER = "Hajimi0721owo"
UPSTREAM_REPO = "HachiMic"
UPSTREAM_BRANCH = "main"
UPSTREAM_URL = f"https://github.com/{UPSTREAM_OWNER}/{UPSTREAM_REPO}"
API_BASE = f"https://api.github.com/repos/{UPSTREAM_OWNER}/{UPSTREAM_REPO}"

# Paths inside HachiMic/ belonging exclusively to the desktop client.
# They are ALWAYS preserved across upstream updates so theme/mascot/UI never vanish.
PRESERVED_REL_PATHS = (
    "web/art/gemini",
    "web/gemini-client.js",
    "web/styles/gemini-theme.css",
    "web/theme-boot.js",
)

MIRROR_PREFIXES = (
    "",
    "https://ghfast.top/",
    "https://gh-proxy.com/",
)

PYPI_MIRRORS = ("", "https://pypi.tuna.tsinghua.edu.cn/simple", "https://mirrors.aliyun.com/pypi/simple")
CHECK_TTL_SECONDS = 6 * 3600


def _parse_semver(tag: str) -> tuple[int, ...]:
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(tag or ""))
    if not m:
        return (0, 0, 0)
    return tuple(int(x or 0) for x in m.groups())


def _infer_local_version() -> str:
    changelog = HACHI_DIR / "CHANGELOG.md"
    if changelog.is_file():
        try:
            text = changelog.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^##\s+v?(\d+\.\d+\.\d+)", text, re.MULTILINE)
            if m:
                return f"v{m.group(1)}"
        except OSError:
            pass
    return "v0.0.0"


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
            "User-Agent": "HachiMic-Desktop-Updater/1.0",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class UpdateManager:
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

    # --- Settings & local version -------------------------------------------------------------

    def get_settings(self) -> dict:
        cfg = _read_json(VOICE_HOME / "settings.json", {})
        raw = cfg.get("update") if isinstance(cfg.get("update"), dict) else {}
        channel = raw.get("channel") if raw.get("channel") in {"release", "main"} else "release"
        return {
            "channel": channel,
            "auto_check": raw.get("auto_check", True) is not False,
            "auto_apply": bool(raw.get("auto_apply", False)),
        }

    def update_settings(self, channel=None, auto_check=None, auto_apply=None) -> dict:
        cfg_path = VOICE_HOME / "settings.json"
        cfg = _read_json(cfg_path, {})
        cur = self.get_settings()
        if channel in {"release", "main"}:
            cur["channel"] = channel
        if auto_check is not None:
            cur["auto_check"] = bool(auto_check)
        if auto_apply is not None:
            cur["auto_apply"] = bool(auto_apply)
        cfg["update"] = cur
        _write_json(cfg_path, cfg)
        # Invalidate cached check if channel changed
        with self._lock:
            if self._last_check and self._last_check.get("channel") != cur["channel"]:
                self._last_check = None
        return cur

    def current_record(self) -> dict:
        rec = _read_json(VERSION_FILE, {})
        if not rec.get("tag"):
            rec["tag"] = _infer_local_version()
        rec.setdefault("commit", "")
        rec.setdefault("channel", self.get_settings()["channel"])
        rec.setdefault("updated_at", 0)
        return rec

    def backup_info(self) -> dict:
        ok = (BACKUP_DIR / "studio" / "server.py").is_file()
        meta = _read_json(BACKUP_META, {}) if ok else {}
        return {
            "available": ok,
            "version": meta.get("tag") or "",
            "commit": meta.get("commit") or "",
            "saved_at": meta.get("saved_at") or 0,
        }

    def summary(self) -> dict:
        """Compact summary embedded in /api/status for top-bar badge rendering."""
        cur = self.current_record()
        with self._lock:
            chk = dict(self._last_check) if self._last_check else None
            st = dict(self.state)
        return {
            "repo_url": UPSTREAM_URL,
            "current_version": cur["tag"],
            "current_commit": cur["commit"],
            "channel": self.get_settings()["channel"],
            "update_available": bool(chk and chk.get("update_available")),
            "latest_version": chk.get("latest_version", "") if chk else "",
            "latest_commit": chk.get("latest_commit", "") if chk else "",
            "status": st["status"],
            "restart_required": st["restart_required"],
            "applied_version": st["applied_version"],
        }

    def snapshot(self) -> dict:
        with self._lock:
            st = {**self.state, "logs": list(self.state["logs"][-120:])}
            chk = dict(self._last_check) if self._last_check else None
        st["check"] = chk
        st["current"] = self.current_record()
        st["backup"] = self.backup_info()
        st["settings"] = self.get_settings()
        st["repo_url"] = UPSTREAM_URL
        return st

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

    # --- Check upstream -----------------------------------------------------------------------

    def check(self, force: bool = False, channel: str = None) -> dict:
        settings = self.get_settings()
        ch = channel if channel in {"release", "main"} else settings["channel"]
        cur = self.current_record()
        now = int(time.time())

        with self._lock:
            cached = self._last_check
            if (
                not force
                and cached
                and cached.get("channel") == ch
                and not cached.get("error")
                and (now - cached.get("checked_at", 0)) < CHECK_TTL_SECONDS
            ):
                return {**cached, "backup": self.backup_info(), "settings": settings}

        result = {
            "repo_url": UPSTREAM_URL,
            "channel": ch,
            "current_version": cur["tag"],
            "current_commit": cur["commit"],
            "latest_version": "",
            "latest_commit": "",
            "latest_title": "",
            "published_at": "",
            "release_notes": "",
            "recent_commits": [],
            "download_url": "",
            "update_available": False,
            "checked_at": now,
            "error": "",
            "backup": self.backup_info(),
            "settings": settings,
        }

        try:
            rel = None
            try:
                rel = _http_json(f"{API_BASE}/releases/latest", timeout=10)
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise

            commits = _http_json(f"{API_BASE}/commits?sha={UPSTREAM_BRANCH}&per_page=5", timeout=10)
            recent = [
                {
                    "sha": c["sha"][:7],
                    "full_sha": c["sha"],
                    "date": c["commit"]["committer"]["date"],
                    "message": c["commit"]["message"].splitlines()[0],
                }
                for c in (commits if isinstance(commits, list) else [])
            ]
            result["recent_commits"] = recent

            if ch == "release" and rel and rel.get("tag_name"):
                latest_tag = str(rel["tag_name"]).strip()
                result["latest_version"] = latest_tag
                result["latest_title"] = str(rel.get("name") or latest_tag)
                result["published_at"] = str(rel.get("published_at") or "")
                result["release_notes"] = str(rel.get("body") or "").strip()[:3500]
                result["download_url"] = f"{UPSTREAM_URL}/archive/refs/tags/{latest_tag}.zip"
                if recent:
                    result["latest_commit"] = recent[0]["sha"]
                result["update_available"] = _parse_semver(latest_tag) > _parse_semver(cur["tag"])
            else:
                # Track latest commit on main branch
                if not recent:
                    raise RuntimeError("无法获取 GitHub 主线提交列表。")
                head = recent[0]
                latest_tag = str(rel.get("tag_name") or "").strip() if rel else ""
                result["latest_version"] = f"{latest_tag or 'main'}@{head['sha']}"
                result["latest_commit"] = head["sha"]
                result["latest_title"] = head["message"]
                result["published_at"] = head["date"]
                result["release_notes"] = "\n".join(
                    f"- [{c['sha']}] {c['message']}" for c in recent
                )
                result["download_url"] = f"{UPSTREAM_URL}/archive/{head['full_sha']}.zip"
                if cur["commit"]:
                    result["update_available"] = cur["commit"][:7] != head["sha"][:7]
                else:
                    # Never synced from main yet; compare tag or treat as updatable when newer
                    result["update_available"] = (
                        not latest_tag
                        or _parse_semver(latest_tag) >= _parse_semver(cur["tag"])
                    )
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                result["error"] = "GitHub API 访问频率受限，请稍后再试。"
            else:
                result["error"] = f"检查更新失败（HTTP {exc.code}），请检查网络连接。"
        except Exception as exc:
            result["error"] = f"无法连接 GitHub 检查更新：{exc}"

        with self._lock:
            self._last_check = result
        return result

    # --- Download, verify & apply update ------------------------------------------------------

    def start_update(self, channel: str = None) -> dict:
        with self._lock:
            if self.state["status"] == "running":
                return self.snapshot()
            self.state = {
                "status": "running",
                "percent": 3,
                "stage": "正在检查上游版本信息…",
                "error": "",
                "restart_required": False,
                "applied_version": "",
                "logs": [],
                "started_at": int(time.time()),
                "finished_at": 0,
            }
        self._thread = threading.Thread(
            target=self._run_update, args=(channel,), daemon=True, name="hachimic-updater"
        )
        self._thread.start()
        return self.snapshot()

    def _download_zip(self, url: str, dest: Path):
        last_err = None
        for prefix in MIRROR_PREFIXES:
            target_url = f"{prefix}{url}" if prefix else url
            label = prefix.rstrip("/") or "github.com"
            self._log(f"尝试下载更新包：{label} …")
            try:
                req = urllib.request.Request(
                    target_url, headers={"User-Agent": "HachiMic-Desktop-Updater/1.0"}
                )
                with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
                    total = int(resp.headers.get("Content-Length") or 0)
                    done = 0
                    while True:
                        chunk = resp.read(128 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if total > 0:
                            pct = 15 + int(35 * min(1.0, done / total))
                            with self._lock:
                                self.state["percent"] = max(self.state["percent"], pct)
                if dest.stat().st_size < 10_000:
                    raise RuntimeError("下载文件体积异常偏小")
                with zipfile.ZipFile(dest, "r") as zf:
                    if zf.testzip() is not None:
                        raise RuntimeError("压缩包校验损坏")
                self._log(f"更新包下载并校验成功（{dest.stat().st_size // 1024} KB）。", "更新包下载完成", 52)
                return
            except Exception as exc:
                last_err = exc
                self._log(f"通过 {label} 下载失败：{exc}")
                dest.unlink(missing_ok=True)
        raise RuntimeError(f"所有线路下载均失败：{last_err}")

    def _extract_safe(self, zip_path: Path, dest_dir: Path) -> Path:
        shutil.rmtree(dest_dir, ignore_errors=True)
        dest_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = [n for n in zf.namelist() if n and not n.startswith("__MACOSX/")]
            if not names:
                raise RuntimeError("更新包为空。")
            root_prefix = names[0].split("/")[0] + "/"
            for info in zf.infolist():
                if not info.filename.startswith(root_prefix):
                    continue
                rel = info.filename[len(root_prefix):]
                if not rel or rel.endswith("/"):
                    continue
                parts = Path(rel).parts
                if ".." in parts or Path(rel).is_absolute():
                    raise RuntimeError(f"更新包包含非法路径：{rel}")
                out_path = dest_dir / rel
                out_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(out_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        # Sanity check core upstream files
        for req_rel in ("studio/server.py", "studio/service.py", "studio/archive.py", "web/index.html"):
            if not (dest_dir / req_rel).is_file():
                raise RuntimeError(f"更新包结构不完整，缺少核心文件：{req_rel}")
        # Syntax-check every Python module in staged studio/ before touching the live folder
        for py_file in (dest_dir / "studio").glob("*.py"):
            py_compile.compile(str(py_file), doraise=True)
        return dest_dir

    def _preserve_gemini_assets(self, src_root: Path, dst_root: Path):
        for rel in PRESERVED_REL_PATHS:
            src = src_root / rel
            dst = dst_root / rel
            if not src.exists():
                continue
            if src.is_dir():
                shutil.rmtree(dst, ignore_errors=True)
                shutil.copytree(src, dst)
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

    def _create_backup(self, current_rec: dict):
        self._log("正在备份当前 HachiMic 程序文件（支持随时一键回滚）…", "备份当前版本", 66)
        shutil.rmtree(BACKUP_DIR, ignore_errors=True)
        BACKUP_DIR.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            HACHI_DIR,
            BACKUP_DIR,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        _write_json(BACKUP_META, {**current_rec, "saved_at": int(time.time())})

    def _sync_requirements(self, staged: Path):
        req_file = staged / "requirements.txt"
        py_exe = VENV_DIR / "Scripts" / "python.exe"
        if not req_file.is_file() or not py_exe.is_file() or not UV_EXE.is_file():
            return
        # Only install genuinely missing lightweight packages; never overwrite pinned torch/torchaudio.
        wanted = []
        for raw in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            pkg = re.split(r"[<>=!~;\[\s]", line, maxsplit=1)[0].strip().lower()
            if pkg in {"", "torch", "torchaudio", "torchvision", "mlx", "mlx-audio"}:
                continue
            wanted.append((pkg, line))
        if not wanted:
            return
        # Check which ones are missing
        check_code = (
            "import importlib.metadata as m, json, sys;"
            "installed={d.metadata['Name'].lower().replace('_','-') for d in m.distributions() if d.metadata and d.metadata['Name']};"
            "print(json.dumps(sorted(installed)))"
        )
        kwargs = {"capture_output": True, "text": True, "timeout": 15}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        res = subprocess.run([str(py_exe), "-c", check_code], **kwargs)
        if res.returncode != 0:
            return
        installed = set(json.loads(res.stdout.splitlines()[-1]))
        missing = [line for pkg, line in wanted if pkg.replace("_", "-") not in installed]
        if not missing:
            return
        self._log(f"检测到上游新增轻量依赖，正在补充安装：{', '.join(missing)}", "补充新版本依赖", 76)
        env = os.environ.copy()
        env["UV_CACHE_DIR"] = str(BASE_DIR / "tools" / "uv-cache")
        for mirror in PYPI_MIRRORS:
            cmd = [str(UV_EXE), "pip", "install", "--python", str(py_exe), *missing]
            if mirror:
                cmd += ["--index-url", mirror]
            r = subprocess.run(cmd, env=env, **kwargs)
            if r.returncode == 0:
                self._log("新增依赖安装完成。")
                return
        self._log("警告：部分新增可选依赖未能自动安装，核心配音功能不受影响。")

    def _apply_staging_to_live(self, staged: Path):
        self._log("正在无损写入新版本并保留桌面定制主题与资产…", "应用更新文件", 84)
        # Preserve all custom desktop files inside staged first
        self._preserve_gemini_assets(HACHI_DIR, staged)

        staged_files = set()
        for p in staged.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                rel = p.relative_to(staged)
                staged_files.add(rel.as_posix())
                target = HACHI_DIR / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, target)

        # Remove obsolete upstream files no longer in the new version (never touch preserved assets)
        preserved_norm = [p.rstrip("/") for p in PRESERVED_REL_PATHS]
        for p in list(HACHI_DIR.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            rel_posix = p.relative_to(HACHI_DIR).as_posix()
            if any(rel_posix == keep or rel_posix.startswith(keep + "/") for keep in preserved_norm):
                continue
            if rel_posix not in staged_files:
                p.unlink(missing_ok=True)

        # Clean stale __pycache__ so restart loads freshly updated modules
        for cache_dir in list(HACHI_DIR.rglob("__pycache__")):
            shutil.rmtree(cache_dir, ignore_errors=True)

    def _run_update(self, channel: str = None):
        zip_path = VOICE_HOME / "update_download.zip"
        try:
            chk = self.check(force=True, channel=channel)
            if chk.get("error"):
                raise RuntimeError(chk["error"])
            if not chk.get("download_url"):
                raise RuntimeError("未找到可用的更新包下载地址。")

            target_ver = chk["latest_version"]
            self._log(
                f"目标版本：{target_ver}（通道：{chk['channel']}，上游：{UPSTREAM_URL}）",
                f"准备下载 {target_ver}",
                12,
            )
            self._download_zip(chk["download_url"], zip_path)

            self._log("正在解压并校验上游代码完整性…", "校验更新包", 58)
            staged = self._extract_safe(zip_path, STAGING_DIR)
            self._create_backup(self.current_record())
            self._sync_requirements(staged)
            self._apply_staging_to_live(staged)

            new_rec = {
                "tag": target_ver.split("@")[0] if "@" in target_ver else target_ver,
                "commit": chk.get("latest_commit", ""),
                "channel": chk["channel"],
                "title": chk.get("latest_title", ""),
                "published_at": chk.get("published_at", ""),
                "updated_at": int(time.time()),
            }
            _write_json(VERSION_FILE, new_rec)

            # Refresh cached check state so badge reflects up-to-date
            with self._lock:
                if self._last_check:
                    self._last_check["current_version"] = new_rec["tag"]
                    self._last_check["current_commit"] = new_rec["commit"]
                    self._last_check["update_available"] = False
                self.state["status"] = "done"
                self.state["percent"] = 100
                self.state["stage"] = f"已更新至 {target_ver}，请点击「立即重启」生效"
                self.state["restart_required"] = True
                self.state["applied_version"] = target_ver
                self.state["finished_at"] = int(time.time())
            self._log(f"更新完成！桌面定制主题、自动导出与全部音色/模型均已无损保留。", "更新完成", 100)
        except Exception as exc:
            with self._lock:
                self.state["status"] = "error"
                self.state["error"] = str(exc)
                self.state["stage"] = "更新中断（原有版本未受损）"
                self.state["finished_at"] = int(time.time())
            self._log(f"错误：{exc}")
        finally:
            zip_path.unlink(missing_ok=True)
            shutil.rmtree(STAGING_DIR, ignore_errors=True)

    # --- Rollback -----------------------------------------------------------------------------

    def rollback(self) -> dict:
        with self._lock:
            if self.state["status"] == "running":
                raise RuntimeError("更新正在进行中，无法回滚。")
        info = self.backup_info()
        if not info["available"]:
            raise RuntimeError("暂无可回滚的上一版本备份。")

        self._log("正在从自动备份恢复上一版本…", "正在回滚", 40)
        # Keep current custom desktop assets safe in temp before restoring backup
        tmp_restore = VOICE_HOME / "rollback_staging"
        try:
            shutil.rmtree(tmp_restore, ignore_errors=True)
            shutil.copytree(BACKUP_DIR, tmp_restore)
            self._apply_staging_to_live(tmp_restore)
            meta = _read_json(BACKUP_META, {})
            restored_ver = meta.get("tag") or _infer_local_version()
            _write_json(VERSION_FILE, {
                "tag": restored_ver,
                "commit": meta.get("commit", ""),
                "channel": meta.get("channel", self.get_settings()["channel"]),
                "updated_at": int(time.time()),
            })
            with self._lock:
                self._last_check = None
                self.state["status"] = "done"
                self.state["percent"] = 100
                self.state["error"] = ""
                self.state["stage"] = f"已回滚到 {restored_ver}，点击「立即重启」生效"
                self.state["restart_required"] = True
                self.state["applied_version"] = restored_ver
                self.state["finished_at"] = int(time.time())
            return self.snapshot()
        finally:
            shutil.rmtree(tmp_restore, ignore_errors=True)

    # --- Background auto-check / optional silent auto-apply -----------------------------------

    def start_background_check(self, is_busy_fn=None):
        settings = self.get_settings()
        if not settings["auto_check"]:
            return

        def worker():
            time.sleep(4.0)  # Let startup & UI paint finish first
            chk = self.check(force=False)
            if chk.get("error") or not chk.get("update_available"):
                return
            if not self.get_settings().get("auto_apply"):
                return
            # Wait politely if user is actively synthesizing audio
            for _ in range(60):
                try:
                    if not (callable(is_busy_fn) and is_busy_fn()):
                        break
                except Exception:
                    break
                time.sleep(2.0)
            self.start_update()

        threading.Thread(target=worker, daemon=True, name="hachimic-auto-update").start()


GLOBAL_UPDATER = UpdateManager()

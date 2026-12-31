"""HachiMic Native Windows Desktop Client (WebView2 / pywebview).

Portable across machines: resolves all paths dynamically relative to the app folder.
Features:
- True native Windows desktop window (no browser chrome, no black CMD window)
- Cloud Dream Pastel Lavender splash screen while HachiMic engine starts
- Native Windows folder picker bridge for customizable auto-export directory
- Built-in hardware diagnostics & one-click environment/model installer
- Clean shutdown on window close: releases port 8794, the `control` lock file and all
  RAM/VRAM by ending the process cleanly.
"""
import base64
import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
HACHI_DIR = BASE_DIR / "HachiMic"
VOICE_HOME = BASE_DIR / "hachimic-home"
MODELS_DIR = BASE_DIR / "models"
ICON_PATH = BASE_DIR / "client" / "gemini_app.ico"
AVATAR_PATH = HACHI_DIR / "web" / "art" / "gemini" / "avatar.png"
LOG_DIR = VOICE_HOME / "logs"
PORT = 8794

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
if str(HACHI_DIR) not in sys.path:
    sys.path.insert(0, str(HACHI_DIR))

# pythonw.exe has no console: route every warning / crash into a log file the user can send us.
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    filename=str(LOG_DIR / "desktop.log"), level=logging.INFO, encoding="utf-8",
    format="%(asctime)s %(levelname)s %(message)s",
)
if sys.stdout is None or sys.stderr is None:  # pythonw
    _null = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or _null
    sys.stderr = sys.stderr or _null

from client import hardware_check as hw  # noqa: E402

# Dynamically add discovered FFmpeg binary directory to PATH (works on any machine)
_ff = hw._detect_ffmpeg()
if _ff.get("installed") and _ff.get("path"):
    _ff_dir = str(Path(_ff["path"]).parent)
    if _ff_dir not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _ff_dir + os.pathsep + os.environ.get("PATH", "")

os.environ["VOICE_HOME"] = str(VOICE_HOME)
os.environ["VOICE_PORT"] = str(PORT)
os.environ["PYTHONIOENCODING"] = "utf-8"

try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HachiMic.Desktop.VoiceStudio.1")
except Exception:
    pass

import webview  # noqa: E402
from client import client_updater as hachi_client_updater  # noqa: E402
from client import desktop_overlay as overlay  # noqa: E402
from client import tray_manager  # noqa: E402
from client import updater as hachi_updater  # noqa: E402
from studio import server as hachi_server  # noqa: E402
from studio import service as hachi_service  # noqa: E402
from studio import settings as hachi_settings  # noqa: E402

# Install the non-destructive desktop overlay BEFORE any Studio / Server is created so every
# desktop enhancement stays intact even after upstream HachiMic/ is updated cleanly.
overlay.install_overlay()

LOCAL_ORIGIN = hachi_settings.URL  # http://127.0.0.1:8794

# Concave four-point star sigil (blue -> violet -> pink) used on the splash.
STAR_SVG = (
    '<svg class="sigil" viewBox="0 0 100 100" aria-hidden="true"><defs>'
    '<linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#638cff"/><stop offset=".55" stop-color="#8b6eff"/>'
    '<stop offset="1" stop-color="#e06bc7"/></linearGradient></defs>'
    '<path fill="url(#g)" d="M50 2C53 30 70 47 98 50C70 53 53 70 50 98C47 70 30 53 2 50C30 47 47 30 50 2Z"/></svg>'
)


def build_splash_html() -> str:
    avatar_b64 = ""
    if AVATAR_PATH.is_file():
        avatar_b64 = base64.b64encode(AVATAR_PATH.read_bytes()).decode("ascii")
    img_tag = (f'<img class="avatar" src="data:image/png;base64,{avatar_b64}" alt="HachiMic">'
               if avatar_b64 else STAR_SVG)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden;
    font-family: "Microsoft YaHei UI", "PingFang SC", -apple-system, sans-serif;
    background:
      radial-gradient(900px 520px at 12% 8%, rgba(120,140,255,.22), transparent 60%),
      radial-gradient(760px 520px at 92% 92%, rgba(240,110,190,.18), transparent 60%),
      radial-gradient(520px 360px at 85% 10%, rgba(250,200,90,.12), transparent 60%),
      linear-gradient(160deg, #fbfaff 0%, #f2edff 100%);
    color: #241f3d;
    display: flex; align-items: center; justify-content: center;
  }}
  .sparkle {{ position: fixed; width: 14px; height: 14px; opacity: .55; animation: twinkle 3.2s ease-in-out infinite; }}
  .sparkle path {{ fill: #a996ff; }}
  .s1 {{ top: 16%; left: 18%; }} .s2 {{ top: 24%; right: 20%; width: 10px; animation-delay: .8s; }}
  .s3 {{ bottom: 20%; left: 24%; width: 9px; animation-delay: 1.6s; }} .s4 {{ bottom: 14%; right: 16%; animation-delay: 2.2s; }}
  @keyframes twinkle {{ 0%,100% {{ transform: scale(.6) rotate(0); opacity: .25; }} 50% {{ transform: scale(1.1) rotate(45deg); opacity: .8; }} }}
  .card {{
    position: relative; text-align: center; padding: 42px 58px 36px; border-radius: 30px;
    background: rgba(255,255,255,.82);
    border: 1px solid rgba(154,134,255,.30);
    box-shadow: 0 24px 60px rgba(114,92,224,.16), inset 0 1px 0 rgba(255,255,255,.9);
    backdrop-filter: blur(18px);
  }}
  .card::before {{
    content: ""; position: absolute; inset: -1px; border-radius: 30px; padding: 1px; pointer-events: none;
    background: linear-gradient(135deg, rgba(99,140,255,.55), rgba(139,110,255,.25) 45%, rgba(224,107,199,.55));
    -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
    -webkit-mask-composite: xor; mask-composite: exclude;
  }}
  .avatar, .sigil {{
    width: 108px; height: 108px; border-radius: 30px; margin-bottom: 18px;
    box-shadow: 0 12px 30px rgba(122,102,255,.30), 0 0 0 4px rgba(255,255,255,.9);
    animation: floaty 3s ease-in-out infinite;
  }}
  .sigil {{ box-shadow: none; }}
  @keyframes floaty {{ 0%,100% {{ transform: translateY(0); }} 50% {{ transform: translateY(-6px); }} }}
  h1 {{
    font-size: 21px; font-weight: 700; margin-bottom: 8px; letter-spacing: .3px;
    background: linear-gradient(120deg, #5b7cf7 0%, #8b6eff 50%, #e06bc7 100%);
    -webkit-background-clip: text; background-clip: text; color: transparent;
  }}
  p {{ font-size: 13.5px; color: #6c6490; min-height: 1.5em; }}
  .bar {{ width: 220px; height: 4px; margin: 22px auto 0; border-radius: 99px; background: #ebe5ff; overflow: hidden; }}
  .bar i {{ display: block; width: 38%; height: 100%; border-radius: 99px;
    background: linear-gradient(90deg, #638cff, #8b6eff, #f43f8e, #f5b83d);
    animation: sweep 1.6s cubic-bezier(.6,.1,.3,.9) infinite; }}
  @keyframes sweep {{ 0% {{ transform: translateX(-110%); }} 100% {{ transform: translateX(290%); }} }}
  .eyes {{ display: inline-flex; gap: 6px; margin-top: 16px; font-size: 11.5px; color: #8f87b5; align-items: center; }}
  .eyes b {{ width: 7px; height: 7px; border-radius: 50%; display: inline-block; }}
  .eyes b:nth-child(1) {{ background: #f43f8e; box-shadow: 0 0 8px rgba(244,63,142,.6); }}
  .eyes b:nth-child(2) {{ background: #f5b83d; box-shadow: 0 0 8px rgba(245,184,61,.6); }}
  .err p {{ color: #c2334a; }}
  .err .bar {{ display: none; }}
</style>
</head>
<body>
  <svg class="sparkle s1" viewBox="0 0 10 10"><path d="M5 0C5.4 3.6 6.4 4.6 10 5C6.4 5.4 5.4 6.4 5 10C4.6 6.4 3.6 5.4 0 5C3.6 4.6 4.6 3.6 5 0Z"/></svg>
  <svg class="sparkle s2" viewBox="0 0 10 10"><path d="M5 0C5.4 3.6 6.4 4.6 10 5C6.4 5.4 5.4 6.4 5 10C4.6 6.4 3.6 5.4 0 5C3.6 4.6 4.6 3.6 5 0Z"/></svg>
  <svg class="sparkle s3" viewBox="0 0 10 10"><path d="M5 0C5.4 3.6 6.4 4.6 10 5C6.4 5.4 5.4 6.4 5 10C4.6 6.4 3.6 5.4 0 5C3.6 4.6 4.6 3.6 5 0Z"/></svg>
  <svg class="sparkle s4" viewBox="0 0 10 10"><path d="M5 0C5.4 3.6 6.4 4.6 10 5C6.4 5.4 5.4 6.4 5 10C4.6 6.4 3.6 5.4 0 5C3.6 4.6 4.6 3.6 5 0Z"/></svg>
  <div class="card" id="card">
    {img_tag}
    <h1>HachiMic 哈基麦 · 配音工作室</h1>
    <p id="msg">正在唤醒本地配音引擎，请稍候片刻喵…</p>
    <div class="bar"><i></i></div>
    <div class="eyes"><b></b><b></b><span>本地运行 · 文稿与声音不上传</span></div>
  </div>
</body>
</html>"""


def repair_relocated_settings():
    """If the whole app folder was moved/copied, remap stale absolute model paths to ./models."""
    cfg_path = VOICE_HOME / "settings.json"
    if not cfg_path.is_file():
        return
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(cfg, dict):
        return
    changed = False
    for key, dir_name in (
        ("tts06", "Qwen3-TTS-0.6B-Base"),
        ("tts", "Qwen3-TTS-1.7B-Base"),
        ("gguf06", "Qwen3-TTS-0.6B-GGUF-Q8"),
        ("asr", "SenseVoiceSmall-int8"),
    ):
        raw = cfg.get(key)
        local = MODELS_DIR / dir_name
        if isinstance(raw, str) and raw and not Path(raw).is_dir() and local.is_dir():
            cfg[key] = str(local)
            changed = True
            logging.info("Remapped relocated model path for %s", key)
    if changed:
        hachi_settings.save_json(cfg_path, cfg)


class DesktopController:
    def __init__(self):
        self.server = None
        self.server_thread = None
        self.window = None
        self.tray = tray_manager.TrayManager(self, ICON_PATH)
        self._stopped = False
        self._force_exit = False
        self._lock = threading.Lock()

    def get_close_action(self) -> str:
        return overlay.get_client_prefs()["close_action"]

    def set_close_action(self, action: str) -> dict:
        return overlay.set_client_prefs(close_action=action)

    def _window_on_app(self) -> bool:
        if self.window is None:
            return False
        try:
            url = self.window.get_current_url() or ""
        except Exception:
            return False
        return url == LOCAL_ORIGIN or url.startswith(LOCAL_ORIGIN + "/")

    def hide_to_tray(self):
        busy = self.is_synthesizing() or self.installer_running()
        self.tray.hide_to_tray(busy=busy)

    def restore_window(self):
        self.tray.restore_window()

    def force_quit(self):
        """Immediately exit the app (used by Close dialog '退出应用' and Tray '彻底退出')."""
        self._force_exit = True
        self.tray.dispose()
        self.stop_server()
        self.cancel_installer()
        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                os._exit(0)

    def handle_closing(self) -> bool:
        """Intercept top-right × click: respect remembered preference or show close dialog."""
        if self._force_exit or not self._window_on_app():
            self.tray.dispose()
            return True

        action = self.get_close_action()
        synthesizing = self.is_synthesizing()
        installing = self.installer_running()
        busy = synthesizing or installing

        if action == "tray":
            threading.Thread(target=self.hide_to_tray, daemon=True).start()
            return False
        if action == "exit" and not busy:
            self.tray.dispose()
            return True

        # Ask via in-app close dialog (also triggered if action=='exit' while busy)
        payload = json.dumps({
            "synthesizing": synthesizing,
            "installing": installing,
            "remembered": action,
        }, ensure_ascii=False)

        def _prompt():
            try:
                if self.window is not None:
                    self.window.evaluate_js(f"window.__hachimicAskClose?.({payload})")
            except Exception as exc:
                logging.warning("Close dialog JS call failed (%s); falling back to hide_to_tray.", exc)
                self.hide_to_tray()

        threading.Thread(target=_prompt, daemon=True).start()
        return False

    def ensure_default_export_dir(self):
        cfg = hachi_settings.config()
        if "auto_export" not in cfg:
            # export_dir stays empty => portable default (hachimic-home\takes) wherever the app lives.
            cfg["auto_export"] = True
            hachi_settings.save_json(hachi_settings.CONFIG, cfg)
        (VOICE_HOME / "takes").mkdir(parents=True, exist_ok=True)

    def start_server(self):
        repair_relocated_settings()
        self.ensure_default_export_dir()
        hachi_settings.private_dir(hachi_settings.HOME)
        live = self._is_port_live()
        if live:
            # Another HachiMic instance (e.g. voice.cmd / a second window) already serves this home.
            logging.info("Port %s already served by a live HachiMic; reusing it.", PORT)
            return
        if hachi_server.TOKEN.is_file():
            # Stale lock from a crash / forced kill: nobody answers on the port, safe to clear.
            hachi_server.TOKEN.unlink(missing_ok=True)
        srv = hachi_server.LocalServer(defer_listen=True)
        try:
            hachi_server.TOKEN.write_text(srv.token, encoding="ascii")
            srv.studio = hachi_service.Studio()
            srv.server_activate()
        except Exception:
            srv.server_close()
            self._release_token(srv.token)
            raise
        self.server = srv
        self.server_thread = threading.Thread(
            target=srv.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True, name="hachimic-http"
        )
        self.server_thread.start()

    @staticmethod
    def _release_token(token):
        try:
            if hachi_server.TOKEN.is_file() and hachi_server.TOKEN.read_text(encoding="ascii") == token:
                hachi_server.TOKEN.unlink(missing_ok=True)
        except OSError:
            pass

    def stop_server(self):
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
        srv, self.server = self.server, None
        if srv is None:
            return
        try:
            # Cancel any in-flight synthesis so the worker stops touching the GPU.
            for job in list(getattr(srv.studio.renders, "jobs", {}).values()):
                try:
                    job.cancel.set()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            srv.shutdown()
        except Exception:
            pass
        try:
            srv.server_close()
        except Exception:
            pass
        self._release_token(srv.token)
        try:
            from client import ggml_engine
            ggml_engine.shutdown_all_ggml_servers()
        except Exception:
            pass
        logging.info("HachiMic server on %s stopped, control lock released.", PORT)

    @staticmethod
    def _is_port_live() -> bool:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req = urllib.request.Request(f"{LOCAL_ORIGIN}/api/status", headers={"X-Voice-Studio": "1"})
            with opener.open(req, timeout=1.0) as r:
                return r.status == 200
        except Exception:
            return False

    def _studio(self):
        return self.server.studio if self.server else None

    def pick_export_folder(self):
        if self.window is None:
            return {"changed": False}
        studio = self._studio()
        cur_dir = (studio.archive.export_config()["export_dir"]
                   if studio else str(VOICE_HOME / "takes"))
        if not Path(cur_dir).is_dir():
            cur_dir = str(VOICE_HOME / "takes")
        result = self.window.create_file_dialog(webview.FileDialog.FOLDER, directory=cur_dir)
        if not result:
            return {"changed": False}
        chosen = result[0] if isinstance(result, (list, tuple)) else str(result)
        chosen = str(chosen).strip()
        if not chosen:
            return {"changed": False}
        if studio:
            updated = studio.archive.update_export_config(export_dir=chosen)
        else:
            from studio.archive import Archive
            updated = Archive().update_export_config(export_dir=chosen)
        return {"changed": True, **updated}

    def open_export_folder(self):
        studio = self._studio()
        if studio:
            return studio.archive.open_export_dir()
        from studio.archive import Archive
        return Archive().open_export_dir()

    def installer_running(self) -> bool:
        eng = sys.modules.get("client.installer_engine")
        if eng and eng.GLOBAL_RUNNER.snapshot().get("status") == "running":
            return True
        return hachi_updater.GLOBAL_UPDATER.snapshot().get("status") == "running"

    def is_synthesizing(self) -> bool:
        studio = self._studio()
        if not studio:
            return False
        jobs = getattr(studio.renders, "jobs", {})
        return any(not j.done.is_set() for j in list(jobs.values()))

    def restart_client(self):
        """Release port 8794 & control lock cleanly, launch a fresh client, and close this one."""
        def _do():
            time.sleep(0.25)
            self._force_exit = True
            self.tray.dispose()
            self.stop_server()
            time.sleep(0.35)
            pyw = BASE_DIR / "venv-qwen" / "Scripts" / "pythonw.exe"
            exe = str(pyw) if pyw.is_file() else sys.executable
            script = str(Path(__file__).resolve())
            try:
                subprocess.Popen([exe, script], cwd=str(HACHI_DIR))
            except Exception:
                logging.error("Failed to respawn desktop client:\n%s", traceback.format_exc())
                return
            if self.window is not None:
                try:
                    self.window.destroy()
                except Exception:
                    os._exit(0)
        threading.Thread(target=_do, daemon=True, name="hachimic-restart").start()
        return {"restarting": True}

    def cancel_installer(self):
        eng = sys.modules.get("client.installer_engine")
        if eng is not None:
            try:
                eng.GLOBAL_RUNNER.cancel()
            except Exception:
                pass


class JsBridge:
    """JS-exposed bridge. No public attributes (pywebview would introspect them), and every call
    is refused unless the window is currently showing the local studio origin, so a page that
    somehow navigated elsewhere can never drive the native folder dialog or Explorer."""

    def __init__(self, ctrl: DesktopController):
        self._ctrl = ctrl

    def _trusted(self) -> bool:
        win = self._ctrl.window
        try:
            url = (win.get_current_url() or "") if win is not None else ""
        except Exception:
            return False
        return url == LOCAL_ORIGIN or url.startswith(LOCAL_ORIGIN + "/")

    def pick_export_folder(self):
        if not self._trusted():
            return {"changed": False, "error": "untrusted"}
        try:
            return self._ctrl.pick_export_folder()
        except hachi_settings.StudioError as exc:
            return {"changed": False, "error": str(exc)}

    def open_export_folder(self):
        if not self._trusted():
            return {"error": "untrusted"}
        try:
            return self._ctrl.open_export_folder()
        except hachi_settings.StudioError as exc:
            return {"error": str(exc)}

    def restart_client(self):
        if not self._trusted():
            return {"error": "untrusted"}
        return self._ctrl.restart_client()

    def close_decision(self, action: str, remember: bool = False):
        if not self._trusted():
            return {"error": "untrusted"}
        act = str(action or "").strip()
        if act not in {"tray", "exit"}:
            return {"error": "invalid action"}
        if remember:
            self._ctrl.set_close_action(act)
        if act == "tray":
            threading.Thread(target=self._ctrl.hide_to_tray, daemon=True).start()
            return {"ok": True, "action": "tray", "remembered": bool(remember)}
        threading.Thread(target=self._ctrl.force_quit, daemon=True).start()
        return {"ok": True, "action": "exit", "remembered": bool(remember)}

    def get_close_action(self):
        if not self._trusted():
            return {"error": "untrusted"}
        return {"close_action": self._ctrl.get_close_action()}

    def set_close_action(self, action: str):
        if not self._trusted():
            return {"error": "untrusted"}
        try:
            return self._ctrl.set_close_action(action)
        except hachi_settings.StudioError as exc:
            return {"error": str(exc)}


def _try_wake_existing_instance() -> bool:
    """If another desktop client is already running (e.g. minimized in tray), wake its window."""
    if not hachi_server.TOKEN.is_file():
        return False
    try:
        token = hachi_server.TOKEN.read_text(encoding="ascii").strip()
        if not token:
            return False
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            f"{LOCAL_ORIGIN}/api/show-window",
            data=b"{}",
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Voice-Studio": "1",
                "X-Voice-Control": token,
            },
        )
        with opener.open(req, timeout=1.5) as resp:
            if resp.status == 200:
                info = json.loads(resp.read().decode("utf-8"))
                return bool(info.get("shown"))
    except Exception:
        pass
    return False


def main():
    os.chdir(str(HACHI_DIR))
    if _try_wake_existing_instance():
        logging.info("Woke existing HachiMic desktop instance from tray; exiting duplicate launcher.")
        return

    ctrl = DesktopController()
    bridge = JsBridge(ctrl)
    overlay.register_desktop_hooks(
        show_window=ctrl.restore_window,
        on_export=ctrl.tray.notify_export_done,
    )

    window = webview.create_window(
        title="HachiMic 哈基麦 · 配音工作室",
        html=build_splash_html(),
        js_api=bridge,
        width=1280,
        height=840,
        min_size=(960, 640),
        background_color="#faf8ff",
        text_select=True,
        resizable=True,
    )
    ctrl.window = window

    def on_closing():
        return ctrl.handle_closing()

    def on_closed():
        ctrl.tray.dispose()
        ctrl.stop_server()

    window.events.closing += on_closing
    window.events.closed += on_closed

    def bootstrap_and_navigate():
        try:
            ctrl.start_server()
            for _ in range(60):
                if ctrl._is_port_live():
                    break
                time.sleep(0.25)
            window.load_url(LOCAL_ORIGIN + "/")
            ctrl.tray.setup()
            hachi_client_updater.CLIENT_UPDATER.start_background_check()
            hachi_updater.GLOBAL_UPDATER.start_background_check(is_busy_fn=ctrl.is_synthesizing)
        except Exception as exc:
            logging.error("Startup failed: %s\n%s", exc, traceback.format_exc())
            hint = "端口 8794 可能被其他程序占用，或运行环境不完整。" if isinstance(exc, OSError) else ""
            msg = json.dumps(f"启动失败：{exc} {hint}日志：{LOG_DIR / 'desktop.log'}", ensure_ascii=False)
            try:
                window.evaluate_js(
                    f"document.getElementById('card').classList.add('err');"
                    f"document.getElementById('msg').textContent = {msg};"
                )
            except Exception:
                pass

    cache_dir = VOICE_HOME / "webview_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    try:
        webview.start(
            bootstrap_and_navigate,
            gui="edgechromium",
            private_mode=False,
            storage_path=str(cache_dir),
            icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
            debug=False,
        )
    except Exception:
        logging.critical("Fatal error:\n%s", traceback.format_exc())
    finally:
        ctrl.tray.dispose()
        ctrl.stop_server()
        ctrl.cancel_installer()
        logging.shutdown()
        # Daemon worker threads may still hold CUDA contexts; end the process right away so
        # RAM / VRAM are returned to the OS immediately and nothing lingers in Task Manager.
        os._exit(0)


if __name__ == "__main__":
    main()

"""Native Windows System Tray (NotifyIcon) manager for HachiMic Desktop Client.

Uses the WinForms runtime already loaded by pywebview (zero extra dependencies).
All WinForms control operations are safely marshaled onto the Form's UI thread via Invoke.
"""
import logging
import threading
from pathlib import Path


class TrayManager:
    """Manages the Windows system tray icon, right-click menu, balloon tips and window restore."""

    def __init__(self, ctrl, icon_path: Path):
        self._ctrl = ctrl
        self._icon_path = Path(icon_path)
        self._notify_icon = None
        self._menu = None
        self._icon_obj = None
        self._pref_items = {}
        self._balloon_shown = False
        self._lock = threading.Lock()
        self._disposed = False

    def _get_form(self):
        win = self._ctrl.window
        if win is None:
            return None
        try:
            from webview.platforms.winforms import BrowserView
            return BrowserView.instances.get(win.uid)
        except Exception:
            return None

    def _on_ui(self, fn):
        form = self._get_form()
        if form is None or getattr(form, "IsDisposed", False):
            return False
        try:
            from System import Action
            if form.InvokeRequired:
                form.Invoke(Action(fn))
            else:
                fn()
            return True
        except Exception as exc:
            logging.warning("Tray UI dispatch failed: %s", exc)
            return False

    def setup(self):
        """Create the tray icon (hidden until first minimize or always visible? Always ready & visible)."""
        def _create():
            with self._lock:
                if self._notify_icon is not None or self._disposed:
                    return
            import clr
            clr.AddReference("System.Windows.Forms")
            clr.AddReference("System.Drawing")
            import System.Drawing as SD
            import System.Windows.Forms as WF

            form = self._get_form()
            ni = WF.NotifyIcon()
            if self._icon_path.is_file():
                self._icon_obj = SD.Icon(str(self._icon_path))
                ni.Icon = self._icon_obj
            elif form is not None and getattr(form, "Icon", None) is not None:
                ni.Icon = form.Icon
            else:
                ni.Icon = SD.SystemIcons.Application
            ni.Text = "HachiMic 哈基麦 · 配音工作室"

            menu = WF.ContextMenuStrip()

            item_show = WF.ToolStripMenuItem("✦ 显示主窗口")
            item_show.Font = SD.Font(item_show.Font, SD.FontStyle.Bold)
            item_show.Click += lambda s, e: self._run_bg(self.restore_window)
            menu.Items.Add(item_show)

            item_dir = WF.ToolStripMenuItem("打开配音导出目录")
            item_dir.Click += lambda s, e: self._run_bg(self._ctrl.open_export_folder)
            menu.Items.Add(item_dir)

            menu.Items.Add(WF.ToolStripSeparator())

            item_pref = WF.ToolStripMenuItem("点关闭(×)时")
            self._pref_items = {}
            for code, label in (
                ("ask", "每次询问（推荐）"),
                ("tray", "最小化至托盘"),
                ("exit", "直接退出应用"),
            ):
                sub = WF.ToolStripMenuItem(label)
                sub.CheckOnClick = False
                sub.Click += lambda s, e, c=code: self._run_bg(lambda: self._select_close_pref(c))
                item_pref.DropDownItems.Add(sub)
                self._pref_items[code] = sub
            menu.Items.Add(item_pref)

            menu.Items.Add(WF.ToolStripSeparator())

            item_quit = WF.ToolStripMenuItem("彻底退出 HachiMic")
            item_quit.Click += lambda s, e: self._run_bg(self._ctrl.force_quit)
            menu.Items.Add(item_quit)

            # Sync checkmarks right before the menu pops up
            menu.Opening += lambda s, e: self._sync_pref_checks()

            ni.ContextMenuStrip = menu

            def _on_mouse_click(sender, args):
                if args.Button == WF.MouseButtons.Left:
                    self._run_bg(self.restore_window)

            ni.MouseClick += _on_mouse_click
            ni.DoubleClick += lambda s, e: self._run_bg(self.restore_window)
            ni.BalloonTipClicked += lambda s, e: self._run_bg(self.restore_window)
            ni.Visible = True

            with self._lock:
                self._notify_icon = ni
                self._menu = menu
            self._sync_pref_checks()

        self._on_ui(_create)

    @staticmethod
    def _run_bg(fn):
        threading.Thread(target=fn, daemon=True).start()

    def _sync_pref_checks(self):
        cur = self._ctrl.get_close_action()
        for code, item in self._pref_items.items():
            try:
                item.Checked = (code == cur)
            except Exception:
                pass

    def _select_close_pref(self, action: str):
        self._ctrl.set_close_action(action)
        self._on_ui(self._sync_pref_checks)

    def hide_to_tray(self, busy: bool = False):
        self.setup()

        def _hide():
            form = self._get_form()
            if form is not None:
                form.Hide()
            ni = self._notify_icon
            if ni is not None:
                ni.Visible = True
                if busy:
                    ni.Text = "HachiMic 哈基麦 · 后台配音中…"
                    self._show_balloon(
                        "后台配音进行中",
                        "已最小化至系统托盘，配音完成后将自动保存到导出目录，点击托盘图标可随时恢复。",
                    )
                elif not self._balloon_shown:
                    self._balloon_shown = True
                    ni.Text = "HachiMic 哈基麦 · 配音工作室"
                    self._show_balloon(
                        "已最小化至系统托盘",
                        "点击右下角托盘图标可随时恢复主窗口，右键可退出或修改关闭选项。",
                    )

        self._on_ui(_hide)

    def restore_window(self):
        def _show():
            import System.Windows.Forms as WF
            form = self._get_form()
            if form is None:
                return
            if not form.Visible:
                form.Show()
            if form.WindowState == WF.FormWindowState.Minimized:
                form.WindowState = WF.FormWindowState.Normal
            # Briefly toggle TopMost so Windows brings the window reliably to the foreground
            prev_top = form.TopMost
            form.TopMost = True
            form.Activate()
            form.BringToFront()
            form.TopMost = prev_top
            if self._notify_icon is not None:
                self._notify_icon.Text = "HachiMic 哈基麦 · 配音工作室"

        self._on_ui(_show)

    def notify_export_done(self, filename: str):
        """When the main window is hidden in tray and a background take finishes, show a gentle balloon."""
        def _tip():
            form = self._get_form()
            if form is None or form.Visible:
                return
            if self._notify_icon is not None:
                self._notify_icon.Text = "HachiMic 哈基麦 · 配音工作室"
                self._show_balloon("配音已完成并自动保存", f"已保存：{filename}")

        self._on_ui(_tip)

    def _show_balloon(self, title: str, text: str, timeout_ms: int = 3500):
        try:
            import System.Windows.Forms as WF
            if self._notify_icon is not None:
                self._notify_icon.ShowBalloonTip(timeout_ms, title, text, getattr(WF.ToolTipIcon, "None"))
        except Exception:
            pass

    def dispose(self):
        def _cleanup():
            with self._lock:
                self._disposed = True
                ni, self._notify_icon = self._notify_icon, None
                menu, self._menu = self._menu, None
                ico, self._icon_obj = self._icon_obj, None
            for obj in (ni, menu, ico):
                if obj is None:
                    continue
                try:
                    if hasattr(obj, "Visible"):
                        obj.Visible = False
                    obj.Dispose()
                except Exception:
                    pass

        if not self._on_ui(_cleanup):
            # Fallback if form is already disposed
            with self._lock:
                self._disposed = True
                ni, self._notify_icon = self._notify_icon, None
            if ni is not None:
                try:
                    ni.Visible = False
                    ni.Dispose()
                except Exception:
                    pass

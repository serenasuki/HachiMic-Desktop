"""Standalone Fresh-Device Hardware Check & One-Click Setup Wizard (WebView2 GUI).

Runs on brand-new Windows computers right after lightweight uv + Python + pywebview bootstrap,
before PyTorch or Qwen3-TTS weights are installed.
"""
import base64
import ctypes
import logging
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
HACHI_DIR = BASE_DIR / "HachiMic"
ICON_PATH = BASE_DIR / "client" / "gemini_app.ico"
AVATAR_PATH = HACHI_DIR / "web" / "art" / "gemini" / "avatar.png"
LOG_DIR = BASE_DIR / "hachimic-home" / "logs"

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(filename=str(LOG_DIR / "setup_gui.log"), level=logging.INFO, encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(message)s")
if sys.stdout is None or sys.stderr is None:  # pythonw has no console
    _null = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stdout or _null
    sys.stderr = sys.stderr or _null

try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HachiMic.Desktop.Installer.1")
except Exception:
    pass

import webview  # noqa: E402
from client import hardware_check as hw  # noqa: E402
from client import installer_engine as eng  # noqa: E402

# Plain template (not an f-string) so CSS/JS braces stay readable; __AVATAR__ is substituted.
WIZARD_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>HachiMic · 新设备硬件体检与一键安装</title>
<style>
  :root {
    --bg: #f8f6ff; --paper: rgba(255,255,255,.86); --ink: #241f3d; --slate: #575079;
    --mute: #857ea6; --edge: #ebe5ff; --line: #dcd2fd; --soft: #f4f0ff;
    --accent: #7a66ff; --deep: #5a44d6; --accent-bg: #efeaff;
    --magenta: #f43f8e; --gold: #f5b83d;
    --star: linear-gradient(120deg, #5f86ff 0%, #8b6eff 50%, #e06bc7 100%);
    --shadow: 0 14px 40px rgba(114,92,224,.12), 0 2px 6px rgba(90,68,214,.06);
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html { scrollbar-width: thin; scrollbar-color: #cfc4ff transparent; }
  body {
    font: 14px/1.55 "Microsoft YaHei UI", "PingFang SC", sans-serif; color: var(--ink);
    background:
      radial-gradient(760px 480px at 8% -4%, rgba(110,140,255,.20), transparent 60%),
      radial-gradient(680px 460px at 100% 100%, rgba(236,110,190,.16), transparent 60%),
      radial-gradient(420px 300px at 96% 4%, rgba(250,200,90,.12), transparent 60%),
      var(--bg);
    background-attachment: fixed;
    padding: 22px 26px 28px; min-height: 100vh;
  }
  .top { display: flex; align-items: center; gap: 16px; margin-bottom: 18px; }
  .top img { width: 60px; height: 60px; border-radius: 18px; box-shadow: 0 8px 22px rgba(122,102,255,.28), 0 0 0 3px #fff; }
  .top h1 { font-size: 20px; letter-spacing: .2px; background: var(--star); -webkit-background-clip: text; background-clip: text; color: transparent; }
  .top p { font-size: 12.5px; color: var(--slate); margin-top: 2px; }
  .eyes { display: inline-flex; gap: 4px; margin-right: 6px; vertical-align: 1px; }
  .eyes i { width: 7px; height: 7px; border-radius: 50%; display: inline-block; }
  .eyes i:first-child { background: var(--magenta); box-shadow: 0 0 6px rgba(244,63,142,.55); }
  .eyes i:last-child { background: var(--gold); box-shadow: 0 0 6px rgba(245,184,61,.55); }
  .loading { display: flex; align-items: center; gap: 12px; padding: 26px; border-radius: 18px; background: var(--paper); border: 1px solid var(--edge); color: var(--slate); box-shadow: var(--shadow); }
  .spin { width: 22px; height: 22px; border-radius: 50%; border: 3px solid var(--edge); border-top-color: var(--accent); animation: spin .9s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .fade { animation: fadeUp .35s ease both; }
  @keyframes fadeUp { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
  .banner {
    position: relative; overflow: hidden; display: flex; gap: 14px; align-items: center;
    padding: 15px 18px; border-radius: 18px; margin-bottom: 14px;
    background: linear-gradient(135deg, rgba(122,102,255,.13), rgba(244,63,142,.08));
    border: 1px solid rgba(154,134,255,.32);
  }
  .banner::after { content: "✦"; position: absolute; right: 18px; top: 6px; font-size: 44px; color: rgba(139,110,255,.13); }
  .banner .badge { flex: none; width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; color: #fff; font-size: 19px; background: var(--star); box-shadow: 0 6px 16px rgba(122,102,255,.3); }
  .banner.ok { background: linear-gradient(135deg, rgba(16,185,129,.14), rgba(122,102,255,.10)); border-color: rgba(16,185,129,.35); }
  .banner.ok .badge { background: linear-gradient(135deg, #10b981, #6d8bff); }
  .banner.err { background: linear-gradient(135deg, rgba(239,68,68,.12), rgba(245,158,11,.10)); border-color: rgba(239,68,68,.35); }
  .banner.err .badge { background: linear-gradient(135deg, #ef4444, #f59e0b); }
  .banner h2 { font-size: 15.5px; margin-bottom: 2px; }
  .banner p { font-size: 12.5px; color: var(--slate); }
  .warns { margin-bottom: 14px; padding: 10px 14px; border-radius: 14px; background: rgba(245,158,11,.10); border: 1px solid rgba(245,158,11,.28); font-size: 12.5px; color: #7a4a06; }
  .warns div + div { margin-top: 3px; }
  .section { font-weight: 700; font-size: 13px; margin: 4px 0 8px; color: var(--ink); display: flex; align-items: center; gap: 6px; }
  .section::before { content: ""; width: 4px; height: 14px; border-radius: 4px; background: var(--star); }
  details.hw-details { margin-bottom: 14px; border-radius: 14px; background: var(--paper); border: 1px solid var(--edge); padding: 10px 14px; }
  details.hw-details summary { cursor: pointer; font-weight: 600; font-size: 13px; color: var(--slate); user-select: none; list-style: none; display: flex; justify-content: space-between; align-items: center; }
  details.hw-details summary::after { content: "展开详情 ▾"; font-size: 12px; color: var(--accent); font-weight: 500; }
  details.hw-details[open] summary::after { content: "收起详情 ▴"; }
  details.hw-details[open] .grid { margin-top: 10px; margin-bottom: 2px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; margin-bottom: 16px; }
  .card { padding: 11px 13px; border-radius: 14px; background: var(--paper); border: 1px solid var(--edge); box-shadow: 0 2px 8px rgba(114,92,224,.05); transition: transform .18s, box-shadow .18s; }
  .card:hover { transform: translateY(-1px); box-shadow: var(--shadow); }
  .card-head { display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: var(--mute); }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .dot.ok { background: #10b981; box-shadow: 0 0 0 3px rgba(16,185,129,.15); }
  .dot.warn { background: #f59e0b; box-shadow: 0 0 0 3px rgba(245,158,11,.15); }
  .dot.err { background: #ef4444; box-shadow: 0 0 0 3px rgba(239,68,68,.15); }
  .card-val { font-weight: 600; font-size: 13px; margin-top: 3px; }
  .card-sub { font-size: 11.5px; color: var(--mute); margin-top: 2px; word-break: break-word; }
  .profiles { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-bottom: 16px; }
  @media (max-width: 640px) { .profiles { grid-template-columns: 1fr; } }
  .pcard {
    font: inherit; color: inherit; text-align: left; padding: 13px 14px; border-radius: 16px; background: var(--paper);
    border: 1.5px solid var(--line); cursor: pointer; display: flex; flex-direction: column; gap: 6px;
    transition: border-color .18s, box-shadow .18s, transform .18s, background .18s;
  }
  .pcard:hover { border-color: #b7a9ff; transform: translateY(-1px); }
  .pcard.sel { border-color: var(--accent); background: linear-gradient(180deg, #fff, var(--accent-bg)); box-shadow: 0 0 0 4px rgba(122,102,255,.14), var(--shadow); }
  .pcard .row { display: flex; justify-content: space-between; align-items: center; width: 100%; gap: 8px; }
  .pcard strong { font-size: 14px; }
  .pcard .model-id { font: 11.5px/1.3 "Cascadia Mono", Consolas, monospace; color: var(--deep); background: var(--soft); padding: 2px 7px; border-radius: 7px; align-self: flex-start; }
  .pcard .desc { font-size: 12px; color: var(--slate); }
  .pcard .meta { font-size: 11.5px; color: var(--mute); }
  .tag { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: var(--soft); color: var(--deep); font-weight: 600; white-space: nowrap; }
  .tag.rec { background: var(--star); color: #fff; }
  .tag.warn { background: rgba(245,158,11,.16); color: #b45309; }
  .bar { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; padding: 14px 16px; border-radius: 16px; background: var(--paper); border: 1px solid var(--edge); box-shadow: var(--shadow); }
  .opts { display: flex; gap: 14px; align-items: center; flex-wrap: wrap; font-size: 13px; color: var(--slate); }
  select { padding: 7px 10px; border-radius: 10px; border: 1px solid var(--line); background: #fff; font: inherit; color: var(--ink); outline: none; }
  select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(122,102,255,.16); }
  input[type=checkbox] { accent-color: var(--accent); width: 15px; height: 15px; }
  .btns { display: flex; gap: 8px; }
  .btn {
    padding: 0 18px; min-height: 40px; border-radius: 12px; border: 1px solid var(--line); background: #fff;
    font: 600 13.5px "Microsoft YaHei UI", sans-serif; cursor: pointer; color: var(--ink);
    transition: transform .15s, box-shadow .18s, background .18s, border-color .18s;
  }
  .btn:hover:not(:disabled) { border-color: var(--accent); background: var(--soft); }
  .btn.primary { background: var(--star); background-size: 160% 100%; color: #fff; border: 0; box-shadow: 0 8px 20px rgba(122,102,255,.32), inset 0 1px 0 rgba(255,255,255,.3); }
  .btn.primary:hover:not(:disabled) { background-position: 100% 0; transform: translateY(-1px); box-shadow: 0 10px 26px rgba(122,102,255,.4); }
  .btn:active:not(:disabled) { transform: translateY(1px); }
  .btn:disabled { opacity: .55; cursor: default; }
  .prog { margin-top: 14px; padding: 14px 16px; border-radius: 16px; background: var(--paper); border: 1px solid var(--edge); box-shadow: var(--shadow); }
  .prog-head { display: flex; justify-content: space-between; font-weight: 600; font-size: 13px; }
  .track { height: 9px; border-radius: 999px; background: var(--edge); overflow: hidden; margin: 9px 0; }
  .fill { position: relative; height: 100%; width: 0%; border-radius: 999px; background: linear-gradient(90deg, #5f86ff, #8b6eff, #e06bc7, #f5b83d); transition: width .35s ease; overflow: hidden; }
  .fill::after { content: ""; position: absolute; inset: 0; background: linear-gradient(90deg, transparent, rgba(255,255,255,.55), transparent); animation: shine 1.6s linear infinite; }
  @keyframes shine { from { transform: translateX(-100%); } to { transform: translateX(100%); } }
  .prog.done .fill::after, .prog.error .fill::after { display: none; }
  .prog.error .prog-head span:first-child { color: #c2334a; }
  .logs {
    max-height: 170px; overflow: auto; font: 11.5px/1.5 "Cascadia Mono", Consolas, monospace;
    background: #f7f5ff; border: 1px solid var(--edge); border-radius: 11px; padding: 9px 11px; white-space: pre-wrap; word-break: break-all; color: var(--slate);
  }
  @media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; } }
</style>
</head>
<body>
  <div class="top">
    __AVATAR__
    <div>
      <h1>HachiMic 哈基麦 · 新设备体检与一键安装向导</h1>
      <p><span class="eyes"><i></i><i></i></span>自动检测电脑硬件兼容性，一键配置隔离 Python 环境、模型权重与桌面客户端</p>
    </div>
  </div>
  <div id="root"><div class="loading"><span class="spin"></span>正在检测本机显卡、CPU、内存、磁盘与网络镜像，请稍候…</div></div>
<script>
let selectedProfile = 'cuda-06';
let selectedSource = 'modelscope';
let pollId = null;

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function loadDiag() {
  clearInterval(pollId);
  document.getElementById('root').innerHTML = '<div class="loading"><span class="spin"></span>正在重新体检，请稍候…</div>';
  let diag;
  try {
    diag = await window.pywebview.api.check_hardware();
  } catch (e) {
    document.getElementById('root').innerHTML = `<div class="banner err"><span class="badge">!</span><div><h2>体检失败</h2><p>${esc(e && e.message || e)}</p></div></div>`;
    return;
  }
  selectedProfile = diag.current_profile || diag.recommended_profile || 'cuda-06';
  selectedSource = diag.recommended_source || 'modelscope';
  const good = diag.verdict === 'excellent' || diag.verdict === 'good';
  const bClass = good ? 'ok' : (diag.verdict === 'insufficient' ? 'err' : '');
  const badge = good ? '✓' : (diag.verdict === 'insufficient' ? '!' : '✦');
  const warns = (diag.warnings || []).length
    ? `<div class="warns">${diag.warnings.map(w => '<div>⚠ ' + esc(w) + '</div>').join('')}</div>` : '';
  const checks = diag.checks.map(c => `
    <div class="card">
      <div class="card-head"><span>${esc(c.label)}</span><span class="dot ${esc(c.level)}"></span></div>
      <div class="card-val">${esc(c.value)}</div>
      <div class="card-sub">${esc(c.detail)}</div>
    </div>`).join('');
  const profiles = diag.profiles.map(p => {
    const tClass = p.recommended ? 'rec' : (p.status === 'ready' ? '' : 'warn');
    const modelName = p.model_id || (p.hf_repo || '').split('/').pop() || p.model_label || '';
    return `<button type="button" class="pcard ${p.id === selectedProfile ? 'sel' : ''}" data-id="${esc(p.id)}">
      <div class="row"><strong>${esc(p.short)}</strong>
        <span class="tag ${tClass}">${esc(p.installed ? '已就绪 · ' + p.status_text : p.status_text)}</span></div>
      <div class="model-id">模型：${esc(modelName)}</div>
      <div class="desc">${esc(p.desc)}</div>
      <div class="meta">下载约 ${p.download_gb} GB · 需空间 ≥ ${p.disk_need_gb} GB</div>
    </button>`;
  }).join('');

  const hasWarn = Boolean((diag.warnings || []).length || diag.checks.some(c => c.level !== 'ok'));
  document.getElementById('root').innerHTML = `<div class="fade">
    <div class="banner ${bClass}"><span class="badge">${badge}</span>
      <div><h2>${esc(diag.headline)}</h2><p>${esc(diag.eta_hint)}</p></div></div>
    ${warns}
    <div class="section">选择安装方案（已为你自动勾选最合适的一项）</div>
    <div class="profiles">${profiles}</div>
    <details class="hw-details" ${hasWarn ? 'open' : ''}>
      <summary>查看详细硬件体检报告（${diag.checks.length} 项）</summary>
      <div class="grid">${checks}</div>
    </details>
    <div class="bar">
      <div class="opts">
        <label>下载通道：<select id="src">
          <option value="modelscope" ${selectedSource==='modelscope'?'selected':''}>国内高速通道（ModelScope / hf-mirror · 推荐）</option>
          <option value="huggingface" ${selectedSource==='huggingface'?'selected':''}>海外官方通道（HuggingFace）</option>
        </select></label>
        <label style="display:inline-flex;gap:6px;align-items:center;cursor:pointer">
          <input type="checkbox" id="lnk" checked> 创建桌面客户端快捷方式</label>
      </div>
      <div class="btns">
        <button type="button" class="btn" id="copyDiag" title="复制脱敏后的硬件与日志信息用于排障">复制诊断报告</button>
        <button type="button" class="btn" id="recheck">重新体检</button>
        ${diag.all_ready ? '<button type="button" class="btn" id="launchNow">直接启动客户端</button>' : ''}
        <button type="button" class="btn primary" id="go">${diag.all_ready ? '一键校验 / 切换方案' : '✦ 按推荐方案一键安装'}</button>
      </div>
    </div>
    <div class="prog" id="prog" hidden>
      <div class="prog-head"><span id="stage">准备中…</span><span id="pct">0%</span></div>
      <div class="track"><div class="fill" id="fill"></div></div>
      <div class="logs" id="logs"></div>
    </div></div>`;

  document.querySelectorAll('.pcard').forEach(b => {
    b.onclick = () => {
      selectedProfile = b.dataset.id;
      document.querySelectorAll('.pcard').forEach(x => x.classList.toggle('sel', x.dataset.id === selectedProfile));
    };
  });
  document.getElementById('src').onchange = e => { selectedSource = e.target.value; };
  document.getElementById('recheck').onclick = loadDiag;
  document.getElementById('copyDiag').onclick = async () => {
    const btn = document.getElementById('copyDiag');
    try {
      const r = await window.pywebview.api.diagnostic_report();
      await navigator.clipboard.writeText(r.report || '');
      btn.textContent = '✓ 已复制报告';
      setTimeout(() => { btn.textContent = '复制诊断报告'; }, 2400);
    } catch (e) {
      btn.textContent = '复制失败';
    }
  };
  const ln = document.getElementById('launchNow');
  if (ln) ln.onclick = () => window.pywebview.api.launch_client();

  const poll = async () => {
    const st = await window.pywebview.api.setup_status();
    const prog = document.getElementById('prog');
    if (!prog) return;
    prog.hidden = st.status === 'idle';
    prog.classList.toggle('done', st.status === 'done');
    prog.classList.toggle('error', st.status === 'error');
    document.getElementById('stage').textContent = st.error ? ('失败：' + st.error) : st.stage;
    document.getElementById('pct').textContent = (st.percent || 0) + '%';
    document.getElementById('fill').style.width = (st.percent || 0) + '%';
    const lg = document.getElementById('logs');
    const stick = lg.scrollTop + lg.clientHeight >= lg.scrollHeight - 8;
    lg.textContent = (st.logs || []).join('\n');
    if (stick) lg.scrollTop = lg.scrollHeight;
    const btn = document.getElementById('go');
    const recheck = document.getElementById('recheck');
    if (st.status === 'running') {
      btn.disabled = true; recheck.disabled = true; btn.textContent = '正在安装中…';
    } else if (st.status === 'done') {
      clearInterval(pollId);
      btn.disabled = false; recheck.disabled = false;
      btn.textContent = '✦ 立即启动 HachiMic 配音工作室';
      btn.onclick = () => window.pywebview.api.launch_client();
    } else if (st.status === 'error') {
      clearInterval(pollId);
      btn.disabled = false; recheck.disabled = false;
      btn.textContent = '重试一键安装（断点续传）';
    }
  };

  document.getElementById('go').onclick = async () => {
    document.getElementById('go').disabled = true;
    document.getElementById('prog').hidden = false;
    await window.pywebview.api.start_setup(selectedProfile, selectedSource, document.getElementById('lnk').checked);
    clearInterval(pollId);
    pollId = setInterval(poll, 800);
    poll();
  };

  // Resume progress if the wizard was re-rendered while an install is running.
  const st0 = await window.pywebview.api.setup_status();
  if (st0.status === 'running') { pollId = setInterval(poll, 800); poll(); }
}

window.addEventListener('pywebviewready', loadDiag);
</script>
</body>
</html>"""


def build_wizard_html() -> str:
    if AVATAR_PATH.is_file():
        avatar_b64 = base64.b64encode(AVATAR_PATH.read_bytes()).decode("ascii")
        avatar = f'<img src="data:image/png;base64,{avatar_b64}" alt="">'
    else:
        avatar = ""
    return WIZARD_HTML.replace("__AVATAR__", avatar)


class WizardBridge:
    def __init__(self):
        self._win = None

    def check_hardware(self):
        return hw.run_diagnostics(check_network=True)

    def start_setup(self, profile: str, source: str, create_shortcut: bool):
        return eng.GLOBAL_RUNNER.start(profile=profile, source=source, create_shortcut=create_shortcut)

    def setup_status(self):
        return eng.GLOBAL_RUNNER.snapshot()

    def diagnostic_report(self):
        from client import desktop_overlay as overlay
        return {"report": overlay.build_diagnostic_report(None)}

    def launch_client(self):
        pyw = BASE_DIR / "venv-qwen" / "Scripts" / "pythonw.exe"
        script = BASE_DIR / "client" / "hachimic_desktop.py"
        if pyw.is_file() and script.is_file():
            subprocess.Popen([str(pyw), str(script)], cwd=str(HACHI_DIR))
            if self._win is not None:
                self._win.destroy()
            return {"ok": True}
        return {"ok": False, "error": "客户端运行环境尚未安装完成"}


def main():
    bridge = WizardBridge()
    win = webview.create_window(
        title="HachiMic 哈基麦 · 新设备体检与一键安装",
        html=build_wizard_html(),
        js_api=bridge,
        width=960,
        height=800,
        min_size=(780, 620),
        background_color="#f8f6ff",
        text_select=True,
    )
    bridge._win = win

    def watch():
        while True:
            try:
                win.confirm_close = eng.GLOBAL_RUNNER.snapshot().get("status") == "running"
            except Exception:
                return
            time.sleep(1.0)

    try:
        webview.start(
            watch,
            gui="edgechromium",
            icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
            debug=False,
            localization={"global.quitConfirmation": "安装仍在进行中，关闭会中断安装（再次运行可断点续传）。确定退出吗？"},
        )
    except Exception:
        logging.critical("Wizard crashed:\n%s", traceback.format_exc())
    finally:
        eng.GLOBAL_RUNNER.cancel()
        os._exit(0)


if __name__ == "__main__":
    main()

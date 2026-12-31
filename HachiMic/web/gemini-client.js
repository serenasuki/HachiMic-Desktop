/**
 * Desktop Client UI Enhancement for HachiMic:
 * - Default Cloud Dream Pastel Lavender light theme + instant Starry Night dark toggle
 * - Auto-export ribbon fused into the sticky glass masthead (native folder picker / open / copy)
 * - Hardware check & one-click setup modal
 * - Collapsible mascot that reflects live synthesis state and dodges small windows
 */
import { api, dialog, escape, notify } from './ui.js'

const THEME_KEY = 'hachimic_gemini_theme'
const MASCOT_COLLAPSED_KEY = 'hachimic_gemini_mascot_collapsed'
const STAR = `<svg class="gemini-sigil" viewBox="0 0 100 100" aria-hidden="true"><defs><linearGradient id="gemini-sg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#638cff"/><stop offset=".55" stop-color="#8b6eff"/><stop offset="1" stop-color="#e06bc7"/></linearGradient></defs><path fill="url(#gemini-sg)" d="M50 2C53 30 70 47 98 50C70 53 53 70 50 98C47 70 30 53 2 50C30 47 47 30 50 2Z"/></svg>`

const MASCOT_STATES = {
  idle: {
    img: '/art/gemini/mascot-idle.png',
    lines: [
      '写好台词点生成，本喵帮你念出来并自动存好哦～',
      '四种哈基米语气都在音色库里，随时切换！',
      '自动保存目录可以随时在上方一键更换喵～',
      'Ctrl + 回车 就能直接开始配音哦～',
    ],
  },
  busy: {
    img: '/art/gemini/mascot-busy.png',
    lines: ['正在认真念台词中，稍等本喵一会儿哦…', '音轨合成中，马上就好啦！'],
  },
  done: {
    img: '/art/gemini/mascot-done.png',
    lines: ['配好啦！已经自动存进你的文件夹咯～'],
  },
}

let exportState = { export_dir: '', auto_export: true, default_dir: '', is_default: true, export_format: 'wav', mp3_available: false }
let updateState = null
let engineLoaded = false
let activeProfile = ''
let currentPlayerTakeId = ''
let lastExported = { path: '', name: '' }
let mascotMood = 'idle'
let mascotLineIdx = 0
let mascotResetTimer = null
let bubbleHideTimer = null
let lastExportAt = 0
const notifiedTakeIds = new Set()

function installUpstreamResilience() {
  // 1) Even after an upstream update overwrites desk.js, detect completed takes with exported_name
  //    from /api/job responses so toast + mascot celebration always fire (deduped by take id),
  //    and track the active take id loaded into #player via /api/audio/<id>.
  const origFetch = window.fetch.bind(window)
  window.fetch = async function (input, init) {
    const resp = await origFetch(input, init)
    try {
      const url = typeof input === 'string' ? input : (input?.url || '')
      if (resp.ok && url.includes('/api/audio/')) {
        const key = url.split('/api/audio/')[1].split(/[?#]/)[0]
        if (/^[a-f0-9]{32}$/.test(key)) currentPlayerTakeId = key
      }
      if (resp.ok && url.endsWith('/api/job')) {
        resp.clone().json().then(job => {
          const take = job?.result
          if (!take?.id || job.state !== 'done' || take.temporary) return
          engineLoaded = true
          currentPlayerTakeId = take.id
          if (take.exported_file || take.exported_name) {
            lastExported = { path: take.exported_file || '', name: take.exported_name || '' }
          }
          setTimeout(() => {
            if (notifiedTakeIds.has(take.id)) return
            if (take.exported_name) {
              window.dispatchEvent(new CustomEvent('hakimi:exported', { detail: take }))
            } else if (take.export_error) {
              window.dispatchEvent(new CustomEvent('hakimi:export-failed', { detail: take }))
            }
          }, 60)
        }).catch(() => {})
      }
    } catch {}
    return resp
  }

  // 2) Even after an upstream update overwrites ui.js, route <a download href="blob:..."> straight
  //    into the custom export folder inside the desktop client.
  const origClick = HTMLAnchorElement.prototype.click
  HTMLAnchorElement.prototype.click = function () {
    if (window.pywebview && !this.dataset.nativeDownload && this.hasAttribute('download') && this.href?.startsWith('blob:')) {
      const anchor = this
      const filename = anchor.download || 'HachiMic.wav'
      origFetch(anchor.href).then(r => r.blob()).then(blob => new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => { const s = String(reader.result || ''); resolve(s.slice(s.indexOf(',') + 1)) }
        reader.onerror = () => reject(reader.error)
        reader.readAsDataURL(blob)
      })).then(data_b64 => api('save-export', { filename, data_b64 })).then(saved => {
        lastExported = { path: saved.path || '', name: saved.name || '' }
        notify(`已保存到导出目录：${saved.name}`, { name: '定位文件', run: () => void revealExportFile(saved.path, saved.name) })
        window.dispatchEvent(new CustomEvent('hakimi:exported', { detail: { exported_name: saved.name, exported_file: saved.path, manual: true } }))
      }).catch(() => {
        anchor.dataset.nativeDownload = '1'
        origClick.call(anchor)
      })
      return
    }
    return origClick.call(this)
  }

  // 3) Keep custom avatar on preset / Hakimi voices + inject player 「存为 MP3」 & 「定位文件」 buttons.
  const enhanceDom = () => {
    document.querySelectorAll('.avatar.monogram').forEach(el => {
      if (el.classList.contains('gemini-avatar')) return
      const text = el.closest('.choose, .pick-voice, .library-card, .answer-name')?.textContent || ''
      if (el.classList.contains('preset') || text.includes('哈基米')) {
        el.classList.remove('monogram')
        el.classList.add('gemini-avatar')
        el.innerHTML = '<img src="/art/gemini/avatar.png" alt="">'
      }
    })
    enhancePlayerActions()
    enhanceSetupPage()
  }
  new MutationObserver(enhanceDom).observe(document.body, { childList: true, subtree: true })
  enhanceDom()
}

let setupPanelLoading = false

async function enhanceSetupPage() {
  if (location.pathname !== '/setup') return
  const helpBox = document.querySelector('#page .paper.help')
  if (!helpBox || helpBox.querySelector('#gemini-desktop-settings') || setupPanelLoading) return
  setupPanelLoading = true

  const sec = document.createElement('section')
  sec.id = 'gemini-desktop-settings'
  sec.innerHTML = `<h2>✦ 桌面客户端设置</h2><p class="muted">正在加载显存、缓存与窗口偏好…</p>`
  helpBox.prepend(sec)
  enhanceSenseVoiceRow(helpBox)
  foldCliSection(helpBox)

  // Fix upstream guide.js hardcoded "PyTorch · CPU" label when running GGML Vulkan / GGML CPU.
  if (activeProfile === 'vulkan-06' || activeProfile === 'ggml-cpu-06') {
    const label = activeProfile === 'vulkan-06' ? 'GGML · Vulkan 显卡加速' : 'GGML · Q8 高速 CPU'
    helpBox.querySelectorAll('p').forEach(p => {
      if (p.textContent.includes('PyTorch · CPU')) {
        p.textContent = p.textContent.replaceAll('PyTorch · CPU', label)
      }
    })
  }

  try {
    const [diag, prefs, cupd] = await Promise.all([
      api('hardware-check'),
      api('client-prefs'),
      api('client-update-status').catch(() => null),
    ])
    if (!sec.isConnected) return
    const totalVram = diag.gpu ? Math.max(2, Math.round((diag.gpu.vram_total_gb || 6) * 2) / 2) : 0
    const maxTick = totalVram ? totalVram + 0.5 : 0
    const curLimit = Number(prefs.vram_limit_gb || 0)
    const sliderVal = (curLimit > 0 && curLimit <= totalVram) ? curLimit : maxTick
    const fmtVram = v => (v >= maxTick || v <= 0) ? '不限制（自动）' : `${Number(v).toFixed(1)} GB / ${totalVram.toFixed(1)} GB`
    const curClose = prefs.close_action || 'ask'
    const cUpdSet = cupd?.settings || { auto_check: true, auto_prompt: true, auto_apply: false }
    const cCurVer = cupd?.current_version || 'v1.1.0'

    const vramBlock = totalVram ? `
      <div class="gemini-vram-row">
        <div class="gemini-vram-head">
          <span>最大显存占用上限（${escape(diag.gpu.name)}）</span>
          <strong id="setup-vram-val">${fmtVram(sliderVal)}</strong>
        </div>
        <input type="range" id="setup-vram-slider" class="gemini-vram-slider" min="2" max="${maxTick}" step="0.5" value="${sliderVal}">
        <div class="gemini-vram-scale"><span>2.0 GB</span><span>0.6B 约需 2.5~3.5 GB · 1.7B 约需 5 GB · 超限自动切 CPU</span><span>不限制</span></div>
      </div>` : ''

    sec.innerHTML = `
      <div class="gemini-setup-sec-head">
        <h2>✦ 桌面客户端设置</h2>
        <div class="gemini-setup-sec-btns">
          <button type="button" class="light" id="setup-open-hw" style="min-height:36px;padding:0 12px">✦ 硬件体检 / 切换模型</button>
          <button type="button" class="light" id="setup-open-upd" style="min-height:36px;padding:0 12px">↑ 检查更新</button>
          <button type="button" class="light" id="setup-copy-diag" style="min-height:36px;padding:0 12px">复制诊断报告</button>
        </div>
      </div>
      <div class="gemini-manage-card" style="margin-top:14px">
        ${vramBlock}
        <div class="gemini-cache-row">
          <div>
            <strong style="font-size:13.5px">清理安装缓存</strong>
            <div class="muted" id="setup-cache-desc" style="font-size:12px">正在统计可释放空间…（仅清理下载安装包缓存，绝不影响模型、音色与历史配音）</div>
          </div>
          <button type="button" class="light" id="setup-clear-cache" style="min-height:36px;padding:0 14px" disabled>统计中…</button>
        </div>
        <div class="gemini-close-pref-row">
          <div>
            <strong style="font-size:13.5px">点右上角关闭 (×) 时</strong>
            <div class="muted" style="font-size:12px">最小化至托盘后，后台将继续完成配音并自动导出</div>
          </div>
          <select id="setup-close-action" class="gemini-select">
            <option value="ask" ${curClose === 'ask' ? 'selected' : ''}>每次询问（推荐）</option>
            <option value="tray" ${curClose === 'tray' ? 'selected' : ''}>最小化至系统托盘</option>
            <option value="exit" ${curClose === 'exit' ? 'selected' : ''}>直接退出应用</option>
          </select>
        </div>
        <div class="gemini-close-pref-row gemini-client-upd-row">
          <div>
            <strong style="font-size:13.5px">客户端本体更新（当前 ${escape(cCurVer)}）</strong>
            <div class="muted" style="font-size:12px">追踪 GitHub 仓库 serenasuki/HachiMic-Desktop 新版发布，保留全部模型与个人数据</div>
          </div>
          <div class="gemini-upd-checks">
            <label class="gemini-check-label"><input type="checkbox" id="setup-cupd-prompt" ${cUpdSet.auto_prompt ? 'checked' : ''}><span>有新版自动弹窗提示</span></label>
            <label class="gemini-check-label"><input type="checkbox" id="setup-cupd-auto" ${cUpdSet.auto_apply ? 'checked' : ''}><span>自动更新客户端</span></label>
          </div>
        </div>
      </div>`

    sec.querySelector('#setup-open-hw').onclick = () => openHardwareWizard()
    sec.querySelector('#setup-open-upd').onclick = () => openUpdateModal()
    sec.querySelector('#setup-copy-diag').onclick = e => void copyDiagnosticReport(e.currentTarget)

    const vSlider = sec.querySelector('#setup-vram-slider')
    if (vSlider) {
      vSlider.oninput = () => { sec.querySelector('#setup-vram-val').textContent = fmtVram(Number(vSlider.value)) }
      vSlider.onchange = async () => {
        const v = Number(vSlider.value)
        const saveVal = v >= maxTick ? 0 : v
        try {
          await api('client-prefs', { vram_limit_gb: saveVal })
          notify(saveVal === 0 ? '显存上限已设为「不限制（自动）」' : `最大显存占用上限已设为 ${saveVal.toFixed(1)} GB，下次生成即刻生效`)
        } catch (err) { notify(err.message) }
      }
    }

    sec.querySelector('#setup-close-action').onchange = async e => {
      try {
        await api('client-prefs', { close_action: e.target.value })
        notify('关闭按钮偏好已保存')
      } catch (err) { notify(err.message) }
    }

    const saveClientUpdPrefs = async () => {
      const auto_prompt = sec.querySelector('#setup-cupd-prompt')?.checked
      const auto_apply = sec.querySelector('#setup-cupd-auto')?.checked
      try {
        await api('client-update-settings', { auto_check: Boolean(auto_prompt || auto_apply), auto_prompt, auto_apply })
        notify('客户端更新偏好已保存')
      } catch (err) { notify(err.message) }
    }
    sec.querySelector('#setup-cupd-prompt')?.addEventListener('change', () => void saveClientUpdPrefs())
    sec.querySelector('#setup-cupd-auto')?.addEventListener('change', () => void saveClientUpdPrefs())

    const cacheBtn = sec.querySelector('#setup-clear-cache')
    const fmtSize = mb => mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`
    const renderCacheDesc = mb => mb < 0.1
      ? '当前已很干净，暂无多余安装缓存可释放（模型、音色与历史配音均受保护）'
      : `当前可释放 ${fmtSize(mb)}（仅清理多余安装包缓存，绝不影响模型、音色与历史配音）`
    void api('cache-info').then(ci => {
      if (!sec.isConnected) return
      const mb = Number(ci?.mb || 0)
      sec.querySelector('#setup-cache-desc').textContent = renderCacheDesc(mb)
      cacheBtn.disabled = mb < 0.1
      cacheBtn.textContent = mb < 0.1 ? '暂无缓存' : `清理缓存 (${fmtSize(mb)})`
    }).catch(() => {
      if (cacheBtn.isConnected) { cacheBtn.disabled = false; cacheBtn.textContent = '清理缓存' }
    })
    cacheBtn.onclick = async () => {
      cacheBtn.disabled = true
      cacheBtn.textContent = '清理中…'
      try {
        const res = await api('clear-cache', {})
        const rem = Number(res.remaining_mb || 0)
        const freed = Number(res.freed_mb || 0)
        sec.querySelector('#setup-cache-desc').textContent = renderCacheDesc(rem)
        cacheBtn.disabled = rem < 0.1
        cacheBtn.textContent = rem < 0.1 ? '已清理' : `仍剩 ${fmtSize(rem)}`
        notify(freed >= 0.1
          ? `已清理安装缓存，释放 ${fmtSize(freed)} 磁盘空间`
          : (rem >= 0.1 ? '部分缓存文件正被程序占用，重启客户端后再试即可清理' : '当前已没有多余缓存需要清理'))
      } catch (err) {
        cacheBtn.disabled = false
        cacheBtn.textContent = '清理缓存'
        notify(err.message)
      }
    }
  } catch (err) {
    if (sec.isConnected) sec.innerHTML = `<h2>✦ 桌面客户端设置</h2><p class="muted">加载设置失败：${escape(err.message)}</p>`
  } finally {
    setupPanelLoading = false
  }
}

let asrPollTimer = null

function enhanceSenseVoiceRow(helpBox) {
  const row = [...helpBox.querySelectorAll('.component')].find(el => el.textContent.includes('SenseVoice'))
  if (!row || row.dataset.asrEnhanced) return
  row.dataset.asrEnhanced = '1'

  const infoDiv = row.querySelector('div')
  const badge = row.querySelector('span')
  if (infoDiv && !infoDiv.querySelector('.gemini-asr-hint')) {
    const hint = document.createElement('p')
    hint.className = 'gemini-asr-hint'
    hint.textContent = '用途：新建音色时自动识别录音原文、配音时核对读音、AI 对话语音输入（可选，约 228 MB，支持断点续传）'
    infoDiv.appendChild(hint)
  }
  if (!badge || !badge.classList.contains('missing')) return

  const ctrl = document.createElement('div')
  ctrl.className = 'gemini-asr-ctrl'
  ctrl.innerHTML = `<button type="button" class="primary gemini-asr-btn" id="gemini-asr-install-btn">✦ 一键安装</button>`
  badge.replaceWith(ctrl)

  const prog = document.createElement('div')
  prog.className = 'gemini-setup-progress gemini-asr-prog'
  prog.hidden = true
  prog.innerHTML = `
    <div class="gemini-setup-head"><span id="gemini-asr-stage">准备中…</span><span id="gemini-asr-pct">0%</span></div>
    <div class="gemini-progress-track"><div class="gemini-progress-fill" id="gemini-asr-fill"></div></div>`
  row.insertAdjacentElement('afterend', prog)

  const btn = ctrl.querySelector('#gemini-asr-install-btn')
  const poll = async () => {
    try {
      const st = await api('asr-status')
      if (!prog.isConnected) return clearInterval(asrPollTimer)
      if (st.status !== 'idle') prog.hidden = false
      prog.classList.toggle('done', st.status === 'done')
      prog.classList.toggle('error', st.status === 'error')
      prog.querySelector('#gemini-asr-stage').textContent = st.error ? `失败：${st.error}` : st.stage
      prog.querySelector('#gemini-asr-pct').textContent = `${st.percent || 0}%`
      prog.querySelector('#gemini-asr-fill').style.width = `${st.percent || 0}%`
      if (st.status === 'running') {
        btn.disabled = true
        btn.textContent = '安装中…'
      } else if (st.status === 'done') {
        clearInterval(asrPollTimer)
        ctrl.innerHTML = `<span style="color:#10b981;font-weight:600;font-size:13px">✓ 已安装</span>`
        notify('SenseVoice 听写组件已安装并自动启用！')
        setMascotState('done', '听写与核对读音组件装好啦，可以直接用咯～')
      } else if (st.status === 'error') {
        clearInterval(asrPollTimer)
        btn.disabled = false
        btn.textContent = '重试安装（断点续传）'
      }
    } catch {}
  }

  btn.onclick = async () => {
    btn.disabled = true
    btn.textContent = '准备中…'
    prog.hidden = false
    try {
      await api('asr-install', {})
      clearInterval(asrPollTimer)
      asrPollTimer = setInterval(poll, 700)
      void poll()
    } catch (err) {
      btn.disabled = false
      btn.textContent = '✦ 一键安装'
      notify(err.message)
    }
  }

  void api('asr-status').then(st => {
    if (st.status === 'running') {
      clearInterval(asrPollTimer)
      asrPollTimer = setInterval(poll, 700)
      void poll()
    }
  }).catch(() => {})
}

function foldCliSection(helpBox) {
  const localSec = helpBox.querySelector('section#local')
  if (!localSec || localSec.dataset.folded) return
  localSec.dataset.folded = '1'
  const origNodes = [...localSec.childNodes]
  const details = document.createElement('details')
  details.className = 'gemini-details gemini-cli-fold'
  const summary = document.createElement('summary')
  summary.textContent = '高级开发者命令行（普通桌面用户无需操作）'
  details.appendChild(summary)

  const inner = document.createElement('div')
  inner.className = 'gemini-cli-inner'
  const tip = document.createElement('p')
  tip.className = 'muted'
  tip.style.marginTop = '8px'
  tip.textContent = '常用功能（硬件体检、切换模型、听写组件安装、缓存清理与检查更新）均已整合为上方图形按钮；仅接入 AI Agent 或命令行排障时需要展开查看。'
  inner.appendChild(tip)
  origNodes.forEach(n => {
    if (n.nodeName === 'H2') return
    inner.appendChild(n)
  })
  details.appendChild(inner)
  localSec.replaceChildren(details)
}

function enhancePlayerActions() {
  const actions = document.querySelector('#player .player-actions')
  if (!actions || actions.querySelector('#gemini-reveal-btn')) return

  const mp3Btn = document.createElement('button')
  mp3Btn.type = 'button'
  mp3Btn.id = 'gemini-mp3-btn'
  mp3Btn.className = 'save gemini-player-btn'
  mp3Btn.title = '导出当前配音为 MP3 到导出目录（体积更小，适合微信/手机发送）'
  mp3Btn.textContent = '存为 MP3'
  mp3Btn.onclick = async () => {
    if (!currentPlayerTakeId) return notify('请先生成或选中一条配音')
    mp3Btn.disabled = true
    const oldTxt = mp3Btn.textContent
    mp3Btn.textContent = '转换中…'
    try {
      const clipText = (document.querySelector('#player .clip-name')?.textContent || '配音').trim()
      const pad = n => String(n).padStart(2, '0')
      const d = new Date()
      const ts = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
      const saved = await api('export-mp3', { id: currentPlayerTakeId, filename: `${ts}_${clipText.slice(0, 18)}.mp3` })
      lastExported = { path: saved.path || '', name: saved.name || '' }
      notify(`已导出 MP3：${saved.name}`, { name: '定位文件', run: () => void revealExportFile(saved.path, saved.name) })
      setMascotState('done', `MP3 导出好啦：${saved.name}`)
    } catch (err) {
      notify(err.message || '导出 MP3 失败')
    } finally {
      mp3Btn.disabled = false
      mp3Btn.textContent = oldTxt
    }
  }

  const revealBtn = document.createElement('button')
  revealBtn.type = 'button'
  revealBtn.id = 'gemini-reveal-btn'
  revealBtn.className = 'save gemini-player-btn'
  revealBtn.title = '打开文件夹并高亮选中刚生成的配音文件，方便直接拖进剪映或微信'
  revealBtn.textContent = '定位文件'
  revealBtn.onclick = () => void revealExportFile(lastExported.path, lastExported.name)

  actions.append(mp3Btn, revealBtn)
  syncPlayerButtons()
}

function syncPlayerButtons() {
  const mp3Btn = document.getElementById('gemini-mp3-btn')
  if (mp3Btn) mp3Btn.hidden = !exportState.mp3_available
}

async function revealExportFile(path = '', name = '') {
  try {
    await api('reveal-export', { path: path || lastExported.path || '', name: name || lastExported.name || '' })
  } catch (err) {
    notify(err.message || '无法定位文件')
  }
}

async function copyDiagnosticReport(btn) {
  const orig = btn?.textContent
  if (btn) { btn.disabled = true; btn.textContent = '生成中…' }
  try {
    const res = await api('diagnostic-report')
    await navigator.clipboard.writeText(res.report || '')
    notify('已复制脱敏诊断报告，可直接粘贴发给作者排查')
    if (btn) btn.textContent = '✓ 已复制'
  } catch (err) {
    notify(err.message || '复制诊断报告失败')
    if (btn) btn.textContent = orig || '复制诊断报告'
  } finally {
    if (btn) setTimeout(() => { btn.disabled = false; btn.textContent = orig || '复制诊断报告' }, 2200)
  }
}

function applyTheme(theme) {
  const mode = theme === 'night' ? 'night' : 'light'
  document.documentElement.dataset.theme = mode
  try { localStorage.setItem(THEME_KEY, mode) } catch {}
  const btn = document.getElementById('gemini-theme-btn')
  if (btn) {
    btn.innerHTML = mode === 'night' ? '<span aria-hidden="true">☀</span><span class="lbl">云梦浅紫</span>' : '<span aria-hidden="true">☾</span><span class="lbl">深空星夜</span>'
    btn.title = mode === 'night' ? '切换到「云梦浅紫」浅色主题' : '切换到「深空星夜」暗色主题'
  }
  window.dispatchEvent(new CustomEvent('hakimi:theme', { detail: mode }))
}

function renderExportBar() {
  const pathEl = document.getElementById('gemini-export-path')
  const toggleEl = document.getElementById('gemini-auto-export')
  const bar = document.getElementById('gemini-export-bar')
  if (pathEl) {
    const dir = exportState.export_dir || '未设置目录'
    pathEl.innerHTML = `${exportState.is_default ? '<b class="gemini-default-tag">默认</b>' : ''}<span class="gemini-path-text">${escape(dir)}</span>`
    pathEl.title = `当前自动保存目录：${dir}\n点击复制路径`
  }
  if (toggleEl) toggleEl.checked = Boolean(exportState.auto_export)
  bar?.classList.toggle('is-off', !exportState.auto_export)
  bar?.classList.toggle('is-broken', exportState.available === false)
  const fmt = exportState.export_format === 'mp3' ? 'mp3' : 'wav'
  document.getElementById('gemini-fmt-wav')?.setAttribute('aria-pressed', String(fmt === 'wav'))
  document.getElementById('gemini-fmt-mp3')?.setAttribute('aria-pressed', String(fmt === 'mp3'))
  const fmtWrap = document.getElementById('gemini-fmt-switch')
  if (fmtWrap) fmtWrap.hidden = !exportState.mp3_available
  syncPlayerButtons()
}

async function refreshExportSettings() {
  try {
    exportState = await api('export-settings')
    renderExportBar()
  } catch (err) {
    console.warn('Failed to load export settings', err)
  }
}

function openManualDirDialog() {
  const modal = dialog(
    '设置自动保存配音目录',
    `<p class="muted" style="margin-bottom:12px">每次「生成配音」完成后，会自动按 <code>日期_音色_台词.wav</code> 保存到此文件夹；重名会自动追加 _2、_3，绝不覆盖。</p>
     <input id="gemini-manual-dir" class="gemini-input" type="text" value="${escape(exportState.export_dir || '')}" placeholder="例如：D:\\我的配音">
     <p class="muted" style="margin-top:8px">默认目录：<code>${escape(exportState.default_dir || '')}</code></p>
     <div class="actions end">
       <button type="button" class="light" id="gemini-dir-reset">恢复默认目录</button>
       <button type="button" class="primary" id="gemini-dir-save">保存目录</button>
     </div>`,
  )
  const save = async (value, msg) => {
    try {
      exportState = await api('export-settings', { export_dir: value })
      renderExportBar()
      modal.close()
      notify(msg + exportState.export_dir)
    } catch (e) {
      notify(e.message)
    }
  }
  modal.querySelector('#gemini-dir-reset').onclick = () => save('', '已恢复默认导出目录：')
  modal.querySelector('#gemini-dir-save').onclick = () => save(modal.querySelector('#gemini-manual-dir').value.trim(), '自动保存目录已更新：')
  modal.querySelector('#gemini-manual-dir').addEventListener('keydown', e => {
    if (e.key === 'Enter') modal.querySelector('#gemini-dir-save').click()
  })
}

async function pickExportFolder() {
  // Prefer the native Windows folder dialog via the pywebview bridge inside the desktop client.
  if (window.pywebview?.api?.pick_export_folder) {
    try {
      const res = await window.pywebview.api.pick_export_folder()
      if (res?.error && res.error !== 'untrusted') return notify(res.error)
      if (res?.changed && res.export_dir) {
        exportState = { ...exportState, ...res }
        renderExportBar()
        notify('已切换自动保存目录：' + res.export_dir)
        setMascotState('done', '新目录设置好啦，以后的配音都会自动存到这里哦～')
      }
      if (!res?.error) return
    } catch (err) {
      console.warn('Native folder dialog error, falling back:', err)
    }
  }
  openManualDirDialog()
}

async function openExportFolder() {
  try {
    if (window.pywebview?.api?.open_export_folder) {
      const res = await window.pywebview.api.open_export_folder()
      if (res?.error && res.error !== 'untrusted') notify(res.error)
      if (!res?.error) return
    }
    await api('open-export-dir', {})
  } catch (err) {
    notify(err.message || '无法打开文件夹')
  }
}

function mountExportBar() {
  if (document.getElementById('gemini-export-bar')) return
  const masthead = document.getElementById('masthead')
  if (!masthead) return

  const wrap = document.createElement('div')
  wrap.id = 'gemini-export-bar'
  wrap.innerHTML = `
    <div class="gemini-export-inner">
      <div class="gemini-export-left">
        <span class="gemini-star-badge">${STAR}<span>配音自动保存</span>
          <span class="gemini-eyes-dots" aria-hidden="true"><i class="eye-m"></i><i class="eye-g"></i></span>
        </span>
        <label class="gemini-switch" title="开启后每次「生成配音」自动保存中文名音频到目标文件夹">
          <input type="checkbox" id="gemini-auto-export" checked role="switch" aria-label="自动保存配音">
        </label>
        <div class="gemini-fmt-switch" id="gemini-fmt-switch" role="group" aria-label="自动保存格式" hidden>
          <button type="button" id="gemini-fmt-wav" aria-pressed="true" title="WAV 无损原声（适合剪映/PR）">WAV</button>
          <button type="button" id="gemini-fmt-mp3" aria-pressed="false" title="MP3 体积更小（适合微信/手机发送）">MP3</button>
        </div>
        <button type="button" class="gemini-path-pill" id="gemini-export-path" title="点击复制路径">正在读取导出目录…</button>
      </div>
      <div class="gemini-export-right">
        <button type="button" class="gemini-mini-btn accent" id="gemini-pick-dir-btn">更改目录</button>
        <button type="button" class="gemini-mini-btn" id="gemini-open-dir-btn">打开目录</button>
        <span class="gemini-sep" aria-hidden="true"></span>
        <button type="button" class="gemini-mini-btn" id="gemini-diag-btn" title="检测电脑配置、模型兼容性并一键配置环境">✦ 硬件体检</button>
        <button type="button" class="gemini-mini-btn" id="gemini-update-btn" title="检查上游 Hajimi0721owo/HachiMic 项目更新">↑ 检查更新</button>
        <button type="button" class="gemini-mini-btn ghost" id="gemini-theme-btn"></button>
      </div>
    </div>`

  // Fused into the sticky glass masthead: a slim second row that stays visible while scrolling.
  masthead.appendChild(wrap)
  masthead.classList.add('has-ribbon')

  wrap.querySelector('#gemini-auto-export').addEventListener('change', async e => {
    try {
      exportState = await api('export-settings', { auto_export: e.target.checked })
      renderExportBar()
      notify(exportState.auto_export ? '已开启自动保存配音' : '已关闭自动保存配音')
    } catch (err) {
      e.target.checked = !e.target.checked
      notify(err.message)
    }
  })

  wrap.querySelector('#gemini-export-path').addEventListener('click', async () => {
    if (!exportState.export_dir) return
    try {
      await navigator.clipboard.writeText(exportState.export_dir)
      notify('已复制目录路径')
    } catch {
      notify(exportState.export_dir)
    }
  })

  wrap.querySelector('#gemini-pick-dir-btn').addEventListener('click', pickExportFolder)
  wrap.querySelector('#gemini-open-dir-btn').addEventListener('click', openExportFolder)
  const setExportFmt = async fmt => {
    try {
      exportState = await api('export-settings', { export_format: fmt })
      renderExportBar()
      notify(fmt === 'mp3' ? '自动保存格式已切换为 MP3（体积更小，适合微信/手机）' : '自动保存格式已切换为 WAV（无损原声，适合剪映/PR）')
    } catch (err) {
      notify(err.message)
    }
  }
  wrap.querySelector('#gemini-fmt-wav').addEventListener('click', () => void setExportFmt('wav'))
  wrap.querySelector('#gemini-fmt-mp3').addEventListener('click', () => void setExportFmt('mp3'))
  wrap.querySelector('#gemini-diag-btn').addEventListener('click', () => openHardwareWizard())
  wrap.querySelector('#gemini-update-btn').addEventListener('click', () => openUpdateModal())
  wrap.querySelector('#gemini-theme-btn').addEventListener('click', () => {
    document.documentElement.classList.add('theme-switching')
    applyTheme(document.documentElement.dataset.theme === 'night' ? 'light' : 'night')
    setTimeout(() => document.documentElement.classList.remove('theme-switching'), 420)
  })

  applyTheme(localStorage.getItem(THEME_KEY) || 'light')
  void refreshExportSettings()
  // On a brand-new machine where no model is ready yet, open the hardware check & one-click setup modal once.
  void api('status').then(st => {
    if (st) {
      engineLoaded = Boolean(st.loaded)
      activeProfile = st.profile || ''
    }
    const diagBtn = document.getElementById('gemini-diag-btn')
    if (st && !st.tts) {
      if (diagBtn) {
        diagBtn.textContent = '✦ 一键体检与配置'
        diagBtn.classList.add('accent', 'attention')
      }
      if (!sessionStorage.getItem('gemini_auto_diag_shown')) {
        sessionStorage.setItem('gemini_auto_diag_shown', '1')
        openHardwareWizard()
      }
    }
    if (st?.update || st?.client_update) applyUpdateBadge(st.update, st.client_update)
  }).catch(() => {})

  // Re-poll after startup background checks finish so the badge & auto-popup trigger automatically.
  setTimeout(() => { void syncUpdateBadge() }, 5500)
  setTimeout(() => { void syncUpdateBadge() }, 12000)
}

function applyUpdateBadge(upstreamSummary, clientSummary) {
  updateState = upstreamSummary || updateState
  const btn = document.getElementById('gemini-update-btn')
  if (!btn) return
  btn.classList.remove('has-update', 'attention', 'accent')

  const cRestart = Boolean(clientSummary?.restart_required)
  const uRestart = Boolean(upstreamSummary?.restart_required)
  const cAvail = Boolean(clientSummary?.update_available)
  const uAvail = Boolean(upstreamSummary?.update_available)

  if (cRestart || uRestart) {
    const ver = cRestart ? (clientSummary.applied_version || clientSummary.latest_version || '新版') : (upstreamSummary.applied_version || '新版')
    btn.classList.add('attention')
    btn.innerHTML = `✦ 重启生效`
    btn.title = `${cRestart ? '桌面客户端' : '上游核心'}已更新至 ${ver}，点击重启客户端`
    if (!sessionStorage.getItem('gemini_restart_notified')) {
      sessionStorage.setItem('gemini_restart_notified', '1')
      notify(`已自动更新至 ${ver}，重启客户端即可生效`, {
        name: '立即重启',
        run: () => void restartDesktopClient(),
      })
      setMascotState('done', `新版本 ${ver} 已经悄悄更新好啦，点顶部按钮就能重启生效哦～`)
    }
  } else if (cAvail) {
    btn.classList.add('accent', 'has-update')
    const ver = clientSummary.latest_version || '新版'
    btn.innerHTML = `<span class="gemini-update-dot" aria-hidden="true"></span><span>客户端 ${escape(ver)}</span>`
    btn.title = `发现桌面客户端新版本 ${ver}（当前 ${clientSummary.current_version || ''}），点击查看更新`
  } else if (uAvail) {
    btn.classList.add('accent', 'has-update')
    const ver = upstreamSummary.latest_version || '新版本'
    btn.innerHTML = `<span class="gemini-update-dot" aria-hidden="true"></span><span>核心 ${escape(ver)}</span>`
    btn.title = `发现上游核心新版本 ${ver}（当前 ${upstreamSummary.current_version || ''}），点击一键无损更新`
    if (!sessionStorage.getItem('gemini_update_notified')) {
      sessionStorage.setItem('gemini_update_notified', '1')
      notify(`发现 HachiMic 上游核心新版本 ${ver}`, { name: '查看更新', run: () => openUpdateModal(false, 'upstream') })
      setMascotState('idle', `发现上游核心新版本 ${ver} 啦，点顶部按钮就能一键无损更新哦～`)
    }
  } else {
    btn.textContent = '↑ 检查更新'
    btn.title = `客户端 ${clientSummary?.current_version || ''} · 核心 ${upstreamSummary?.current_version || ''} · 点击检查更新`
  }

  // Automatic popup prompt when a newer desktop client version is detected on GitHub
  if (clientSummary?.should_prompt && !sessionStorage.getItem('gemini_client_prompted')) {
    if (!document.querySelector('dialog[open]')) {
      sessionStorage.setItem('gemini_client_prompted', '1')
      void openClientUpdatePrompt()
    }
  }
}

async function syncUpdateBadge() {
  try {
    const st = await api('status')
    if (st?.update || st?.client_update) applyUpdateBadge(st.update, st.client_update)
  } catch {}
}

let clientPromptPollTimer = null

async function openClientUpdatePrompt() {
  clearInterval(clientPromptPollTimer)
  let snap
  try {
    snap = await api('client-update-status')
  } catch { return }
  const chk = snap.check || {}
  const needRestart = Boolean(snap.restart_required)
  const latestVer = chk.latest_version || snap.applied_version || snap.current_version
  if (!needRestart && !chk.update_available) return

  const settings = snap.settings || { auto_check: true, auto_prompt: true, auto_apply: false }
  const modal = dialog(
    needRestart ? '✦ 客户端新版本已就绪' : `✦ 发现客户端新版本 ${latestVer}`,
    `
    <div class="gemini-diag-banner verdict-good">
      <img src="/art/gemini/avatar.png" alt="配音助手">
      <div>
        <h3>${escape(needRestart ? `桌面客户端已更新至 ${snap.applied_version || latestVer}` : `发现 GitHub 新版客户端：${latestVer}`)}</h3>
        <p>${escape(needRestart
          ? '点击下方「立即重启生效」，将自动加载最新版客户端，所有模型、音色与配音均不受影响。'
          : `当前版本 ${snap.current_version} → 最新版本 ${latestVer}${chk.published_at ? ' · ' + chk.published_at.slice(0, 10) : ''}`)}</p>
        <p class="gemini-diag-meta">发布页：<a href="${escape(chk.release_url || snap.repo_url)}" target="_blank" rel="noreferrer">${escape(chk.release_url || snap.repo_url)}</a></p>
      </div>
    </div>
    <div class="gemini-section-title">新版更新内容</div>
    <pre class="gemini-release-notes">${escape(chk.release_notes || '包含体验优化与问题修复，建议更新。')}</pre>
    <div class="gemini-prompt-opts">
      <label class="gemini-check-label"><input type="checkbox" id="cp-auto-prompt" ${settings.auto_prompt ? 'checked' : ''}><span>检测到新版时自动弹窗提示</span></label>
      <label class="gemini-check-label"><input type="checkbox" id="cp-auto-apply" ${settings.auto_apply ? 'checked' : ''}><span>发现新版时自动更新客户端</span></label>
    </div>
    <div class="gemini-setup-progress" id="cp-progress" ${snap.status === 'running' ? '' : 'hidden'}>
      <div class="gemini-setup-head"><span id="cp-stage">${escape(snap.stage || '准备中…')}</span><span id="cp-pct">${snap.percent || 0}%</span></div>
      <div class="gemini-progress-track"><div class="gemini-progress-fill" id="cp-fill" style="width:${snap.percent || 0}%"></div></div>
      <div class="gemini-setup-logs" id="cp-logs">${escape((snap.logs || []).join('\n'))}</div>
    </div>
    <div class="actions end" style="margin-top:14px">
      ${needRestart ? '' : `<button type="button" class="light" id="cp-skip">忽略此版本</button>`}
      <button type="button" class="light" id="cp-later">暂不更新</button>
      <button type="button" class="primary" id="cp-go">${needRestart ? '✦ 立即重启生效' : `✦ 立即更新到 ${escape(latestVer)}`}</button>
    </div>`,
    { className: 'gemini-diag-modal', onClose: () => clearInterval(clientPromptPollTimer) },
  )
  const $b = sel => modal.querySelector(sel)
  const saveOpts = async () => {
    const auto_prompt = $b('#cp-auto-prompt').checked
    const auto_apply = $b('#cp-auto-apply').checked
    try {
      await api('client-update-settings', { auto_check: Boolean(auto_prompt || auto_apply), auto_prompt, auto_apply })
      notify('客户端更新偏好已保存')
    } catch (e) { notify(e.message) }
  }
  $b('#cp-auto-prompt').onchange = () => void saveOpts()
  $b('#cp-auto-apply').onchange = () => void saveOpts()
  $b('#cp-later').onclick = () => modal.close()
  $b('#cp-skip')?.addEventListener('click', async () => {
    try {
      await api('client-update-skip', { version: latestVer })
      notify(`已忽略 ${latestVer}，后续发布更高版本时会再次提醒`)
    } catch {}
    modal.close()
    void syncUpdateBadge()
  })

  const poll = async () => {
    try {
      const st = await api('client-update-status')
      if (!modal.open) return clearInterval(clientPromptPollTimer)
      const box = $b('#cp-progress')
      if (st.status !== 'idle') box.hidden = false
      box.classList.toggle('done', st.status === 'done')
      box.classList.toggle('error', st.status === 'error')
      $b('#cp-stage').textContent = st.error ? `失败：${st.error}` : st.stage
      $b('#cp-pct').textContent = `${st.percent || 0}%`
      $b('#cp-fill').style.width = `${st.percent || 0}%`
      const logEl = $b('#cp-logs')
      logEl.textContent = (st.logs || []).join('\n')
      logEl.scrollTop = logEl.scrollHeight
      const goBtn = $b('#cp-go')
      if (st.status === 'running') {
        goBtn.disabled = true
        goBtn.textContent = '正在无损更新客户端…'
      } else if (st.status === 'done' && st.restart_required) {
        clearInterval(clientPromptPollTimer)
        goBtn.disabled = false
        goBtn.textContent = '✦ 立即重启生效'
        goBtn.onclick = () => void restartDesktopClient()
        void syncUpdateBadge()
        setMascotState('done', `客户端更新完成啦！点「立即重启」就能体验新版咯～`)
      } else if (st.status === 'error') {
        clearInterval(clientPromptPollTimer)
        goBtn.disabled = false
        goBtn.textContent = '重试更新'
      }
    } catch {}
  }

  const goBtn = $b('#cp-go')
  if (needRestart) {
    goBtn.onclick = () => void restartDesktopClient()
  } else {
    goBtn.onclick = async () => {
      goBtn.disabled = true
      $b('#cp-progress').hidden = false
      try {
        await api('client-update-apply', {})
        clearInterval(clientPromptPollTimer)
        clientPromptPollTimer = setInterval(poll, 700)
        void poll()
      } catch (e) {
        goBtn.disabled = false
        notify(e.message)
      }
    }
  }
  if (snap.status === 'running') {
    clientPromptPollTimer = setInterval(poll, 700)
    void poll()
  }
}

async function restartDesktopClient() {
  if (window.pywebview?.api?.restart_client) {
    notify('正在重启客户端以应用新版本…')
    try {
      await window.pywebview.api.restart_client()
      return
    } catch {}
  }
  notify('请关闭后重新双击「打开HachiMic配音工作室」以加载新版本。')
}

let updatePollTimer = null

async function openUpdateModal(forceCheck = false, activeTab = 'client') {
  clearInterval(updatePollTimer)
  const modal = dialog('↑ 自动更新中心',
    '<div class="gemini-diag-loading"><span class="gemini-spin"></span>正在连接 GitHub 检查客户端本体与上游核心版本…</div>', {
      className: 'gemini-diag-modal',
      onClose: () => clearInterval(updatePollTimer),
    })
  const body = modal.querySelector('.modal-body')

  async function renderTab(tab, force = false) {
    clearInterval(updatePollTimer)
    activeTab = tab
    body.innerHTML = `<div class="gemini-diag-loading"><span class="gemini-spin"></span>正在检查${tab === 'client' ? '桌面客户端本体（serenasuki/HachiMic-Desktop）' : '上游配音核心（Hajimi0721owo/HachiMic）'}最新版本…</div>`
    if (tab === 'client') await renderClientTab(force)
    else await renderUpstreamTab(force)
  }

  function formatReleaseNotes(text) {
    const safe = escape(String(text || '暂无更新说明。'))
    return safe
      .replace(/^#{1,3}\s+(.+)$/gm, '<strong class="gemini-rn-h">$1</strong>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/^\s*[-*]\s+/gm, '• ')
  }

  function tabsHeader(cur) {
    return `
      <div class="gemini-upd-tabs" role="tablist">
        <button type="button" class="gemini-upd-tab ${cur === 'client' ? 'active' : ''}" data-tab="client" role="tab" aria-selected="${cur === 'client'}">✦ 桌面客户端本体</button>
        <button type="button" class="gemini-upd-tab ${cur === 'upstream' ? 'active' : ''}" data-tab="upstream" role="tab" aria-selected="${cur === 'upstream'}">↑ 上游配音核心</button>
      </div>`
  }

  function bindTabs() {
    body.querySelectorAll('.gemini-upd-tab').forEach(btn => {
      btn.onclick = () => { if (btn.dataset.tab !== activeTab) void renderTab(btn.dataset.tab, false) }
    })
  }

  async function renderClientTab(force) {
    let snap, chk
    try {
      snap = await api('client-update-status')
      chk = (!force && snap.check && !snap.check.error) ? snap.check : await api('client-update-check', { force: true })
      snap = await api('client-update-status')
    } catch (err) {
      body.innerHTML = `${tabsHeader('client')}<p class="muted">检查客户端更新失败：${escape(err.message)}</p>`
      bindTabs()
      return
    }
    if (!modal.open || !body.isConnected) return

    const settings = snap.settings || { auto_check: true, auto_prompt: true, auto_apply: false }
    const backup = snap.backup || { available: false }
    const curVer = snap.current_version || 'v1.2.0'
    const latestVer = chk.latest_version || curVer
    const hasUpdate = Boolean(chk.update_available)
    const needRestart = Boolean(snap.restart_required)
    const verdictClass = needRestart ? 'verdict-good' : (chk.error ? 'verdict-insufficient' : (hasUpdate ? 'verdict-good' : 'verdict-compatible'))

    const headline = needRestart
      ? `客户端已更新至 ${snap.applied_version || latestVer}，重启后生效`
      : chk.error
        ? '暂时无法连接到 GitHub 客户端仓库'
        : hasUpdate
          ? `发现桌面客户端新版本：${latestVer}`
          : `桌面客户端已是最新版本（${curVer}）`

    const sub = needRestart
      ? '点击下方「立即重启生效」，将自动重新打开最新版配音工作室。'
      : chk.error
        ? chk.error
        : `当前版本 ${curVer} → GitHub 最新 ${latestVer}${chk.published_at ? ' · ' + chk.published_at.slice(0, 10) : ''}`

    const installerLink = chk.installer_url
      ? ` · <a href="${escape(chk.installer_url)}" target="_blank" rel="noreferrer">下载完整 .exe 安装包</a>`
      : ''

    body.innerHTML = `
      ${tabsHeader('client')}
      <div class="gemini-diag-banner ${verdictClass}">
        <img src="/art/gemini/avatar.png" alt="配音助手">
        <div>
          <h3>${escape(headline)}</h3>
          <p>${escape(sub)}</p>
          <p class="gemini-diag-meta">客户端仓库：<a href="${escape(chk.repo_url || snap.repo_url)}" target="_blank" rel="noreferrer">serenasuki/HachiMic-Desktop</a>${installerLink}</p>
        </div>
      </div>
      <div class="gemini-safe-pill">✦ 无损热更新：仅更新客户端程序与界面，100% 保留模型权重、音色、历史配音与设置，更新前自动备份支持回滚</div>
      <div class="gemini-section-title">版本更新说明 · ${escape(chk.latest_title || latestVer)}</div>
      <div class="gemini-release-notes">${formatReleaseNotes(chk.release_notes)}</div>
      <div class="gemini-setup-controls">
        <div class="gemini-setup-opts">
          <label class="gemini-check-label"><input type="checkbox" id="gemini-cupd-prompt" ${settings.auto_prompt ? 'checked' : ''}><span>检测到新版时自动弹窗提示</span></label>
          <label class="gemini-check-label"><input type="checkbox" id="gemini-cupd-autoapply" ${settings.auto_apply ? 'checked' : ''}><span>自动更新客户端本体</span></label>
        </div>
        <div class="gemini-setup-btns">
          <button type="button" class="light" id="gemini-cupd-recheck">重新检查</button>
          ${backup.available ? `<button type="button" class="light" id="gemini-cupd-rollback" title="恢复更新前的客户端备份">回滚 (${escape(backup.version || '上一版')})</button>` : ''}
          <button type="button" class="primary" id="gemini-cupd-go">${needRestart ? '✦ 立即重启生效' : (hasUpdate ? `✦ 立即更新到 ${escape(latestVer)}` : '重新同步当前版本')}</button>
        </div>
      </div>
      <div class="gemini-setup-progress" id="gemini-cupd-progress" ${snap.status === 'idle' ? 'hidden' : ''}>
        <div class="gemini-setup-head"><span id="gemini-cupd-stage">${escape(snap.error ? '失败：' + snap.error : snap.stage)}</span><span id="gemini-cupd-pct">${snap.percent || 0}%</span></div>
        <div class="gemini-progress-track"><div class="gemini-progress-fill" id="gemini-cupd-fill" style="width:${snap.percent || 0}%"></div></div>
        <div class="gemini-setup-logs" id="gemini-cupd-logs">${escape((snap.logs || []).join('\n'))}</div>
      </div>`

    bindTabs()
    const $b = sel => body.querySelector(sel)
    const savePrefs = async () => {
      const auto_prompt = $b('#gemini-cupd-prompt').checked
      const auto_apply = $b('#gemini-cupd-autoapply').checked
      try {
        await api('client-update-settings', { auto_check: Boolean(auto_prompt || auto_apply), auto_prompt, auto_apply })
        notify('客户端更新偏好已保存')
      } catch (e) { notify(e.message) }
    }
    $b('#gemini-cupd-prompt').onchange = () => void savePrefs()
    $b('#gemini-cupd-autoapply').onchange = () => void savePrefs()
    $b('#gemini-cupd-recheck').onclick = () => void renderTab('client', true)

    const rbBtn = $b('#gemini-cupd-rollback')
    if (rbBtn) {
      rbBtn.onclick = async () => {
        rbBtn.disabled = true
        rbBtn.textContent = '正在回滚…'
        try {
          await api('client-update-rollback', {})
          notify('客户端已回滚到上一版本，请立即重启生效')
          void syncUpdateBadge()
          void renderTab('client', false)
        } catch (e) {
          rbBtn.disabled = false
          notify(e.message)
        }
      }
    }

    const pollClient = async () => {
      try {
        const st = await api('client-update-status')
        const box = $b('#gemini-cupd-progress')
        if (!box || !modal.open || activeTab !== 'client') return clearInterval(updatePollTimer)
        if (st.status !== 'idle') box.hidden = false
        box.classList.toggle('done', st.status === 'done')
        box.classList.toggle('error', st.status === 'error')
        $b('#gemini-cupd-stage').textContent = st.error ? `失败：${st.error}` : st.stage
        $b('#gemini-cupd-pct').textContent = `${st.percent || 0}%`
        $b('#gemini-cupd-fill').style.width = `${st.percent || 0}%`
        const logEl = $b('#gemini-cupd-logs')
        const stick = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 8
        logEl.textContent = (st.logs || []).join('\n')
        if (stick) logEl.scrollTop = logEl.scrollHeight

        const goBtn = $b('#gemini-cupd-go')
        const recheck = $b('#gemini-cupd-recheck')
        if (st.status === 'running') {
          goBtn.disabled = recheck.disabled = true
          goBtn.textContent = '正在无损更新中…'
        } else if (st.status === 'done' && st.restart_required) {
          clearInterval(updatePollTimer)
          goBtn.disabled = recheck.disabled = false
          goBtn.textContent = '✦ 立即重启应用新版本'
          goBtn.onclick = () => void restartDesktopClient()
          void syncUpdateBadge()
          setMascotState('done', '客户端更新完成啦！点「立即重启」就能体验最新版本咯～')
        } else if (st.status === 'error') {
          clearInterval(updatePollTimer)
          goBtn.disabled = recheck.disabled = false
          goBtn.textContent = '重试更新'
        }
      } catch {}
    }

    const goBtn = $b('#gemini-cupd-go')
    if (needRestart) {
      goBtn.onclick = () => void restartDesktopClient()
    } else {
      goBtn.onclick = async () => {
        goBtn.disabled = true
        $b('#gemini-cupd-progress').hidden = false
        try {
          await api('client-update-apply', {})
          clearInterval(updatePollTimer)
          updatePollTimer = setInterval(pollClient, 700)
          void pollClient()
        } catch (e) {
          goBtn.disabled = false
          notify(e.message)
        }
      }
    }
    if (snap.status === 'running') {
      updatePollTimer = setInterval(pollClient, 700)
      void pollClient()
    }
    void syncUpdateBadge()
  }

  async function renderUpstreamTab(force) {
    let snap, chk
    try {
      snap = await api('update-status')
      chk = (!force && snap.check && !snap.check.error) ? snap.check : await api('update-check', { force: true })
      snap = await api('update-status')
    } catch (err) {
      body.innerHTML = `${tabsHeader('upstream')}<p class="muted">检查上游核心更新失败：${escape(err.message)}</p>`
      bindTabs()
      return
    }
    if (!modal.open || !body.isConnected) return

    const settings = snap.settings || { channel: 'release', auto_check: true, auto_apply: false }
    const backup = snap.backup || { available: false }
    const curVer = chk.current_version || snap.current?.tag || 'v0.4.0'
    const curCommit = chk.current_commit || snap.current?.commit || ''
    const latestVer = chk.latest_version || curVer
    const hasUpdate = Boolean(chk.update_available)
    const needRestart = Boolean(snap.restart_required)
    const verdictClass = needRestart ? 'verdict-good' : (chk.error ? 'verdict-insufficient' : (hasUpdate ? 'verdict-good' : 'verdict-compatible'))

    const headline = needRestart
      ? `已就绪！上游核心 ${snap.applied_version || latestVer} 将在重启后生效`
      : chk.error
        ? '暂时无法连接到上游 GitHub 仓库'
        : hasUpdate
          ? `发现上游核心新版本：${latestVer}`
          : `上游配音核心已是最新版本（${curVer}）`

    const sub = needRestart
      ? '点击下方「立即重启生效」，将自动释放端口并打开最新版本的配音工作室。'
      : chk.error
        ? chk.error
        : `当前版本 ${curVer}${curCommit ? ' (' + curCommit.slice(0, 7) + ')' : ''} → 上游最新 ${latestVer}${chk.published_at ? ' · ' + chk.published_at.slice(0, 10) : ''}`

    const notesText = chk.release_notes || (chk.recent_commits || []).map(c => `- [${c.sha}] ${c.message}`).join('\n') || '暂无更新说明。'

    body.innerHTML = `
      ${tabsHeader('upstream')}
      <div class="gemini-diag-banner ${verdictClass}">
        <img src="/art/gemini/avatar.png" alt="配音助手">
        <div>
          <h3>${escape(headline)}</h3>
          <p>${escape(sub)}</p>
          <p class="gemini-diag-meta">上游仓库：<a href="${escape(chk.repo_url || 'https://github.com/Hajimi0721owo/HachiMic')}" target="_blank" rel="noreferrer">Hajimi0721owo/HachiMic</a></p>
        </div>
      </div>
      <div class="gemini-safe-pill">✦ 无损升级保障：保留桌面定制主题、自定义导出目录、全部音色、历史配音与模型缓存，自动备份支持一键回滚</div>
      <div class="gemini-section-title">${chk.channel === 'main' ? '最近提交记录（main）' : `版本更新说明 · ${escape(chk.latest_title || latestVer)}`}</div>
      <div class="gemini-release-notes">${formatReleaseNotes(notesText)}</div>
      <div class="gemini-setup-controls">
        <div class="gemini-setup-opts">
          <label><span class="muted">更新通道</span>
            <select id="gemini-update-channel" class="gemini-select">
              <option value="release" ${settings.channel === 'release' ? 'selected' : ''}>正式版 Release（推荐）</option>
              <option value="main" ${settings.channel === 'main' ? 'selected' : ''}>开发主线 Main（最新 PR）</option>
            </select>
          </label>
          <label class="gemini-check-label"><input type="checkbox" id="gemini-upd-autocheck" ${settings.auto_check ? 'checked' : ''}><span>启动自动检查</span></label>
          <label class="gemini-check-label"><input type="checkbox" id="gemini-upd-autoapply" ${settings.auto_apply ? 'checked' : ''}><span>静默自动更新</span></label>
        </div>
        <div class="gemini-setup-btns">
          <button type="button" class="light" id="gemini-upd-recheck">重新检查</button>
          ${backup.available ? `<button type="button" class="light" id="gemini-upd-rollback" title="恢复更新前的备份">回滚 (${escape(backup.version || '上一版')})</button>` : ''}
          <button type="button" class="primary" id="gemini-upd-go">${needRestart ? '✦ 立即重启生效' : (hasUpdate ? `✦ 立即更新到 ${escape(latestVer)}` : '重新同步当前版本')}</button>
        </div>
      </div>
      <div class="gemini-setup-progress" id="gemini-upd-progress" ${snap.status === 'idle' ? 'hidden' : ''}>
        <div class="gemini-setup-head"><span id="gemini-upd-stage">${escape(snap.error ? '失败：' + snap.error : snap.stage)}</span><span id="gemini-upd-pct">${snap.percent || 0}%</span></div>
        <div class="gemini-progress-track"><div class="gemini-progress-fill" id="gemini-upd-fill" style="width:${snap.percent || 0}%"></div></div>
        <div class="gemini-setup-logs" id="gemini-upd-logs">${escape((snap.logs || []).join('\n'))}</div>
      </div>`

    bindTabs()
    const $b = sel => body.querySelector(sel)
    const savePrefs = async (recheck = false) => {
      const channel = $b('#gemini-update-channel').value
      const auto_check = $b('#gemini-upd-autocheck').checked
      const auto_apply = $b('#gemini-upd-autoapply').checked
      try {
        await api('update-settings', { channel, auto_check, auto_apply })
        notify('上游更新偏好已保存')
        if (recheck) void renderTab('upstream', true)
      } catch (e) { notify(e.message) }
    }
    $b('#gemini-update-channel').onchange = () => void savePrefs(true)
    $b('#gemini-upd-autocheck').onchange = () => void savePrefs(false)
    $b('#gemini-upd-autoapply').onchange = () => void savePrefs(false)
    $b('#gemini-upd-recheck').onclick = () => void renderTab('upstream', true)

    const rollbackBtn = $b('#gemini-upd-rollback')
    if (rollbackBtn) {
      rollbackBtn.onclick = async () => {
        rollbackBtn.disabled = true
        rollbackBtn.textContent = '正在回滚…'
        try {
          await api('update-rollback', {})
          notify('已回滚到上一版本，请立即重启生效')
          void syncUpdateBadge()
          void renderTab('upstream', false)
        } catch (e) {
          rollbackBtn.disabled = false
          notify(e.message)
        }
      }
    }

    const pollUpdate = async () => {
      try {
        const st = await api('update-status')
        const box = $b('#gemini-upd-progress')
        if (!box || !modal.open || activeTab !== 'upstream') return clearInterval(updatePollTimer)
        if (st.status !== 'idle') box.hidden = false
        box.classList.toggle('done', st.status === 'done')
        box.classList.toggle('error', st.status === 'error')
        $b('#gemini-upd-stage').textContent = st.error ? `失败：${st.error}` : st.stage
        $b('#gemini-upd-pct').textContent = `${st.percent || 0}%`
        $b('#gemini-upd-fill').style.width = `${st.percent || 0}%`
        const logEl = $b('#gemini-upd-logs')
        const stick = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 8
        logEl.textContent = (st.logs || []).join('\n')
        if (stick) logEl.scrollTop = logEl.scrollHeight

        const goBtn = $b('#gemini-upd-go')
        const recheck = $b('#gemini-upd-recheck')
        if (st.status === 'running') {
          goBtn.disabled = recheck.disabled = true
          goBtn.textContent = '正在无损更新中…'
        } else if (st.status === 'done' && st.restart_required) {
          clearInterval(updatePollTimer)
          goBtn.disabled = recheck.disabled = false
          goBtn.textContent = '✦ 立即重启应用新版本'
          goBtn.onclick = () => void restartDesktopClient()
          void syncUpdateBadge()
          setMascotState('done', '上游核心更新完成啦！点「立即重启」就能体验最新版本咯～')
        } else if (st.status === 'error') {
          clearInterval(updatePollTimer)
          goBtn.disabled = recheck.disabled = false
          goBtn.textContent = '重试更新'
        }
      } catch {}
    }

    const goBtn = $b('#gemini-upd-go')
    if (needRestart) {
      goBtn.onclick = () => void restartDesktopClient()
    } else {
      goBtn.onclick = async () => {
        goBtn.disabled = true
        $b('#gemini-upd-progress').hidden = false
        try {
          await api('update-apply', { channel: $b('#gemini-update-channel').value })
          clearInterval(updatePollTimer)
          updatePollTimer = setInterval(pollUpdate, 800)
          void pollUpdate()
        } catch (e) {
          goBtn.disabled = false
          notify(e.message)
        }
      }
    }

    if (snap.status === 'running') {
      updatePollTimer = setInterval(pollUpdate, 800)
      void pollUpdate()
    }
    void syncUpdateBadge()
  }

  await renderTab(activeTab, forceCheck)
}

let setupPollTimer = null

async function openHardwareWizard() {
  clearInterval(setupPollTimer)
  const modal = dialog('✦ 硬件配置体检与一键环境安装',
    '<div class="gemini-diag-loading"><span class="gemini-spin"></span>正在检测显卡、显存、CPU、内存与模型状态，请稍候…</div>', {
      className: 'gemini-diag-modal',
      onClose: () => clearInterval(setupPollTimer),
    })
  const body = modal.querySelector('.modal-body')

  let diag
  try {
    diag = await api('hardware-check')
  } catch (err) {
    body.innerHTML = `<p class="muted">硬件体检失败：${escape(err.message)}</p>`
    return
  }
  if (!modal.open || !body.isConnected) return

  let selectedProfile = diag.current_profile || diag.recommended_profile || 'cuda-06'
  let selectedSource = diag.recommended_source || 'modelscope'

  const warnHtml = diag.warnings?.length
    ? `<div class="gemini-warn-box">${diag.warnings.map(w => `<div>⚠ ${escape(w)}</div>`).join('')}</div>` : ''

  const checksHtml = (diag.checks || []).map(c => `
    <div class="gemini-check-card">
      <div class="gemini-check-head"><span>${escape(c.label)}</span><span class="gemini-dot ${escape(c.level)}"></span></div>
      <div class="gemini-check-val">${escape(c.value)}</div>
      <div class="gemini-check-sub">${escape(c.detail)}</div>
    </div>`).join('')

  const profilesHtml = (diag.profiles || []).map(p => {
    const tagClass = p.recommended ? 'rec' : (p.status === 'ready' ? '' : 'warn')
    const modelName = p.model_id || (p.hf_repo || '').split('/').pop() || p.model_label || ''
    return `
      <button type="button" class="gemini-profile-card ${p.id === selectedProfile ? 'selected' : ''}" data-profile="${escape(p.id)}">
        <div class="gemini-profile-row">
          <strong>${escape(p.short)}</strong>
          <span class="gemini-profile-tag ${tagClass}">${escape(p.installed ? '已安装 · ' + p.status_text : p.status_text)}</span>
        </div>
        <div class="gemini-model-name">模型：<code>${escape(modelName)}</code></div>
        <div class="gemini-profile-desc">${escape(p.desc)}</div>
        <div class="gemini-profile-meta">预计下载约 ${p.download_gb} GB · 需空间 ≥ ${p.disk_need_gb} GB</div>
      </button>`
  }).join('')

  const good = diag.verdict === 'excellent' || diag.verdict === 'good'
  const hasIssues = Boolean(diag.warnings?.length || (diag.checks || []).some(c => c.level !== 'ok'))
  const totalVram = diag.gpu ? Math.max(2, Math.round((diag.gpu.vram_total_gb || 6) * 2) / 2) : 0
  const maxTick = totalVram ? totalVram + 0.5 : 0  // rightmost tick = unlimited (0)
  const curLimit = Number(diag.vram_limit_gb || 0)
  const sliderVal = (curLimit > 0 && curLimit <= totalVram) ? curLimit : maxTick
  const fmtVram = v => (v >= maxTick || v <= 0) ? '不限制（自动）' : `${Number(v).toFixed(1)} GB / ${totalVram.toFixed(1)} GB`
  const vramHtml = totalVram ? `
    <div class="gemini-vram-row">
      <div class="gemini-vram-head">
        <span>最大显存占用上限</span>
        <strong id="gemini-vram-val">${fmtVram(sliderVal)}</strong>
      </div>
      <input type="range" id="gemini-vram-slider" class="gemini-vram-slider" min="2" max="${maxTick}" step="0.5" value="${sliderVal}">
      <div class="gemini-vram-scale"><span>2.0 GB</span><span>0.6B 约需 2.5~3.5 GB · 1.7B 约需 5 GB · 超限自动切 CPU</span><span>不限制</span></div>
    </div>` : ''

  const vkDev = diag.vulkan?.primary
  const engineMeta = [
    diag.gpu ? `PyTorch：${diag.pytorch_index}${diag.torch_version ? ' (' + diag.torch_version + ')' : ''}` : '',
    vkDev ? `Vulkan：${vkDev.name}` : '',
    good ? '✦ 硬件状态良好' : '',
  ].filter(Boolean).join(' · ')

  body.innerHTML = `
    <div class="gemini-diag-banner verdict-${escape(diag.verdict)}">
      <img src="/art/gemini/avatar.png" alt="配音助手">
      <div>
        <h3>${escape(diag.headline)}</h3>
        <p>${escape(diag.eta_hint)}</p>
        <p class="gemini-diag-meta">${escape(engineMeta || 'GGML Q8 量化引擎就绪')}</p>
      </div>
    </div>
    ${warnHtml}
    <div class="gemini-section-title">选择要配置 / 切换的方案（已自动选中推荐项）</div>
    <div class="gemini-profile-list">${profilesHtml}</div>
    <div class="gemini-manage-card">
      ${vramHtml}
      <div class="gemini-cache-row">
        <div>
          <strong style="font-size:13px">清理安装缓存</strong>
          <div class="muted" id="gemini-cache-desc" style="font-size:12px">正在统计可释放空间…（仅清理下载安装包缓存，绝不影响模型、音色与历史配音）</div>
        </div>
        <button type="button" class="light" id="gemini-clear-cache" style="min-height:36px;padding:0 14px" disabled>统计中…</button>
      </div>
    </div>
    <details class="gemini-details" ${hasIssues ? 'open' : ''}>
      <summary>查看详细硬件体检报告（${(diag.checks || []).length} 项）</summary>
      <div class="gemini-diag-grid">${checksHtml}</div>
    </details>
    <div class="gemini-setup-controls">
      <div class="gemini-setup-opts">
        <label><span class="muted">下载通道</span>
          <select id="gemini-setup-source" class="gemini-select">
            <option value="modelscope" ${selectedSource === 'modelscope' ? 'selected' : ''}>国内高速通道（ModelScope / hf-mirror · 推荐）</option>
            <option value="huggingface" ${selectedSource === 'huggingface' ? 'selected' : ''}>海外官方通道（HuggingFace）</option>
          </select>
        </label>
        <label class="gemini-check-label"><input type="checkbox" id="gemini-setup-shortcut" checked><span>同步创建桌面快捷方式</span></label>
      </div>
      <div class="gemini-setup-btns">
        <button type="button" class="light" id="gemini-diag-copy" title="复制脱敏诊断报告用于排障">复制诊断报告</button>
        <button type="button" class="light" id="gemini-diag-recheck">重新体检</button>
        <button type="button" class="primary" id="gemini-setup-go">✦ 按所选方案一键配置</button>
      </div>
    </div>
    <div class="gemini-setup-progress" id="gemini-setup-progress" hidden>
      <div class="gemini-setup-head"><span id="gemini-setup-stage">准备中…</span><span id="gemini-setup-pct">0%</span></div>
      <div class="gemini-progress-track"><div class="gemini-progress-fill" id="gemini-setup-fill"></div></div>
      <div class="gemini-setup-logs" id="gemini-setup-logs"></div>
    </div>`

  const $b = sel => body.querySelector(sel)
  body.querySelectorAll('.gemini-profile-card').forEach(btn => {
    btn.onclick = () => {
      selectedProfile = btn.dataset.profile
      body.querySelectorAll('.gemini-profile-card').forEach(b => b.classList.toggle('selected', b.dataset.profile === selectedProfile))
    }
  })
  $b('#gemini-setup-source').onchange = e => { selectedSource = e.target.value }
  $b('#gemini-diag-copy').onclick = e => void copyDiagnosticReport(e.currentTarget)
  $b('#gemini-diag-recheck').onclick = () => openHardwareWizard()

  const vramSlider = $b('#gemini-vram-slider')
  if (vramSlider) {
    vramSlider.oninput = () => {
      $b('#gemini-vram-val').textContent = fmtVram(Number(vramSlider.value))
    }
    vramSlider.onchange = async () => {
      const v = Number(vramSlider.value)
      const saveVal = v >= maxTick ? 0 : v
      try {
        await api('client-prefs', { vram_limit_gb: saveVal })
        notify(saveVal === 0 ? '显存上限已设为「不限制（自动）」' : `最大显存占用上限已设为 ${saveVal.toFixed(1)} GB，下次生成即刻生效`)
      } catch (err) {
        notify(err.message)
      }
    }
  }

  const clearCacheBtn = $b('#gemini-clear-cache')
  if (clearCacheBtn) {
    const fmtSize = mb => mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`
    const renderCacheDesc = mb => mb < 0.1
      ? '当前已很干净，暂无多余安装缓存可释放（模型、音色与历史配音均受保护）'
      : `当前可释放 ${fmtSize(mb)}（仅清理多余安装包缓存，绝不影响模型、音色与历史配音）`
    void api('cache-info').then(ci => {
      if (!modal.open || !clearCacheBtn.isConnected) return
      const mb = Number(ci?.mb || 0)
      $b('#gemini-cache-desc').textContent = renderCacheDesc(mb)
      clearCacheBtn.disabled = mb < 0.1
      clearCacheBtn.textContent = mb < 0.1 ? '暂无缓存' : `清理缓存 (${fmtSize(mb)})`
    }).catch(() => {
      if (clearCacheBtn.isConnected) { clearCacheBtn.disabled = false; clearCacheBtn.textContent = '清理缓存' }
    })
    clearCacheBtn.onclick = async () => {
      clearCacheBtn.disabled = true
      clearCacheBtn.textContent = '清理中…'
      try {
        const res = await api('clear-cache', {})
        const rem = Number(res.remaining_mb || 0)
        const freed = Number(res.freed_mb || 0)
        $b('#gemini-cache-desc').textContent = renderCacheDesc(rem)
        clearCacheBtn.disabled = rem < 0.1
        clearCacheBtn.textContent = rem < 0.1 ? '已清理' : `仍剩 ${fmtSize(rem)}`
        notify(freed >= 0.1
          ? `已清理安装缓存，释放 ${fmtSize(freed)} 磁盘空间`
          : (rem >= 0.1 ? '部分缓存文件正被程序占用，重启客户端后再试即可清理' : '当前已没有多余缓存需要清理'))
      } catch (err) {
        clearCacheBtn.disabled = false
        clearCacheBtn.textContent = '清理缓存'
        notify(err.message)
      }
    }
  }

  const pollProgress = async () => {
    try {
      const st = await api('setup-status')
      const box = $b('#gemini-setup-progress')
      if (!box || !modal.open) return clearInterval(setupPollTimer)
      if (st.status !== 'idle') box.hidden = false
      box.classList.toggle('done', st.status === 'done')
      box.classList.toggle('error', st.status === 'error')
      $b('#gemini-setup-stage').textContent = st.error ? `失败：${st.error}` : st.stage
      $b('#gemini-setup-pct').textContent = `${st.percent || 0}%`
      $b('#gemini-setup-fill').style.width = `${st.percent || 0}%`
      const logEl = $b('#gemini-setup-logs')
      const stick = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 8
      logEl.textContent = (st.logs || []).join('\n')
      if (stick) logEl.scrollTop = logEl.scrollHeight

      const goBtn = $b('#gemini-setup-go')
      const recheck = $b('#gemini-diag-recheck')
      if (st.status === 'running') {
        goBtn.disabled = recheck.disabled = true
        goBtn.textContent = '正在配置中…'
      } else if (st.status === 'done') {
        clearInterval(setupPollTimer)
        goBtn.disabled = recheck.disabled = false
        goBtn.textContent = '配置完成 · 刷新进入配音'
        goBtn.onclick = () => location.reload()
        notify('环境与模型已一键配置完成！')
        setMascotState('done', '环境和模型都配好啦，马上就能开始配音咯！')
      } else if (st.status === 'error') {
        clearInterval(setupPollTimer)
        goBtn.disabled = recheck.disabled = false
        goBtn.textContent = '重试一键配置（断点续传）'
      }
    } catch {}
  }

  $b('#gemini-setup-go').onclick = async () => {
    const shortcut = $b('#gemini-setup-shortcut').checked
    $b('#gemini-setup-go').disabled = true
    $b('#gemini-setup-progress').hidden = false
    try {
      await api('setup-start', { profile: selectedProfile, source: selectedSource, create_shortcut: shortcut })
      clearInterval(setupPollTimer)
      setupPollTimer = setInterval(pollProgress, 1000)
      void pollProgress()
    } catch (err) {
      $b('#gemini-setup-go').disabled = false
      notify(err.message)
    }
  }

  // Resume live progress if an installation is already running
  void api('setup-status').then(st => {
    if (st.status === 'running' || st.status === 'error' || st.status === 'done') {
      clearInterval(setupPollTimer)
      if (st.status === 'running') setupPollTimer = setInterval(pollProgress, 1000)
      void pollProgress()
    }
  }).catch(() => {})
}

function showBubble(text) {
  const bubble = document.getElementById('gemini-mascot-bubble')
  if (!bubble) return
  bubble.textContent = text
  bubble.classList.remove('is-hidden')
  bubble.style.animation = 'none'
  void bubble.offsetWidth
  bubble.style.animation = ''
  clearTimeout(bubbleHideTimer)
  // Never leave a speech bubble parked over the workspace: fade out unless she is busy.
  if (mascotMood !== 'busy') bubbleHideTimer = setTimeout(() => bubble.classList.add('is-hidden'), 7000)
}

function setMascotState(mood, customText = '') {
  mascotMood = mood
  clearTimeout(mascotResetTimer)
  const img = document.getElementById('gemini-mascot-img')
  const spec = MASCOT_STATES[mood] || MASCOT_STATES.idle
  if (img && img.dataset.src !== spec.img) {
    img.src = spec.img
    img.dataset.src = spec.img
  }
  document.getElementById('gemini-mascot')?.setAttribute('data-mood', mood)
  let line = customText
  if (!line) {
    mascotLineIdx = (mascotLineIdx + 1) % spec.lines.length
    line = spec.lines[mascotLineIdx]
  }
  showBubble(line)
  if (mood === 'done') mascotResetTimer = setTimeout(() => { mascotMood = 'idle'; document.getElementById('gemini-mascot')?.setAttribute('data-mood', 'idle'); const i = document.getElementById('gemini-mascot-img'); if (i) { i.src = MASCOT_STATES.idle.img; i.dataset.src = i.src } }, 9000)
}

function mountMascot() {
  if (document.getElementById('gemini-mascot')) return
  const host = document.createElement('aside')
  host.id = 'gemini-mascot'
  host.setAttribute('aria-label', '桌面看板助手')
  host.dataset.mood = mascotMood
  document.body.appendChild(host)

  const render = collapsed => {
    try { localStorage.setItem(MASCOT_COLLAPSED_KEY, collapsed ? '1' : '0') } catch {}
    host.classList.toggle('collapsed', collapsed)
    if (collapsed) {
      host.innerHTML = `
        <button type="button" class="gemini-mascot-pill" id="gemini-mascot-expand" title="展开小看板">
          <img src="/art/gemini/avatar.png" alt=""><span>✦ 展开看板</span>
        </button>`
      host.querySelector('#gemini-mascot-expand').onclick = () => render(false)
      return
    }
    const spec = MASCOT_STATES[mascotMood] || MASCOT_STATES.idle
    host.innerHTML = `
      <div class="gemini-mascot-bubble" id="gemini-mascot-bubble" role="status">${escape(spec.lines[0])}</div>
      <div class="gemini-mascot-stage" id="gemini-mascot-stage" title="点击换一句提示">
        <span class="gemini-mascot-halo" aria-hidden="true"></span>
        <button type="button" class="gemini-mascot-close" id="gemini-mascot-collapse" title="收起看板" aria-label="收起看板">×</button>
        <img id="gemini-mascot-img" src="${spec.img}" data-src="${spec.img}" alt="看板助手" draggable="false">
      </div>`
    host.querySelector('#gemini-mascot-collapse').onclick = e => {
      e.stopPropagation()
      render(true)
    }
    host.querySelector('#gemini-mascot-stage').onclick = () => setMascotState(mascotMood)
    showBubble(spec.lines[0])
  }

  render(localStorage.getItem(MASCOT_COLLAPSED_KEY) === '1')

  // Watch #generate for live synthesis busy/idle transitions (scoped to #page, attribute-only).
  let wasRunning = false
  const observer = new MutationObserver(() => {
    const gen = document.getElementById('generate')
    const isRunning = Boolean(gen?.classList.contains('running'))
    if (isRunning === wasRunning) return
    wasRunning = isRunning
    if (isRunning) {
      if (!engineLoaded) {
        const isCpu = activeProfile === 'cpu-06'
        const isGgml = activeProfile === 'vulkan-06' || activeProfile === 'ggml-cpu-06'
        const coldHint = isCpu
          ? '首次唤醒配音引擎需要多等 30~50 秒加载模型，正在努力准备中，之后就会快很多啦～'
          : isGgml
            ? '正在通过 GGML 量化引擎预热并缓存音色特征，稍等几秒就会出声哦～'
            : '首次唤醒配音引擎需要多等 10~20 秒加载模型，稍等一下，之后每次生成都会很快哦～'
        setMascotState('busy', coldHint)
        notify(isGgml ? '正在通过 GGML 量化引擎生成配音，首次需短暂缓存音色特征…' : '首次生成正在加载本地模型，请耐心等待片刻，之后就会快很多～')
      } else {
        setMascotState('busy')
      }
    } else setTimeout(() => {
      engineLoaded = true
      if (Date.now() - lastExportAt < 6000) return // export event already celebrated
      setMascotState('idle', '这一轮合成结束啦，可以在下方试听哦～')
    }, 300)
  })
  observer.observe(document.getElementById('page') || document.body, { subtree: true, attributes: true, attributeFilter: ['class'], childList: true })

  window.addEventListener('hakimi:exported', e => {
    if (e.detail?.id) {
      notifiedTakeIds.add(e.detail.id)
      currentPlayerTakeId = e.detail.id
    }
    engineLoaded = true
    const name = e.detail?.exported_name || e.detail?.name || ''
    const filePath = e.detail?.exported_file || e.detail?.path || ''
    if (name || filePath) lastExported = { path: filePath, name }
    lastExportAt = Date.now()
    if (e.detail?.manual) {
      setMascotState('done', `已帮你存进导出目录：${name}`)
      return
    }
    if (name) {
      setMascotState('done', `配好啦！已自动保存：${name}`)
      notify(`已自动保存：${name}`, { name: '定位文件', run: () => void revealExportFile(filePath, name) })
    } else {
      setMascotState('done')
    }
  })
  window.addEventListener('hakimi:export-failed', e => {
    if (e.detail?.id) notifiedTakeIds.add(e.detail.id)
    lastExportAt = Date.now()
    setMascotState('idle', '配音生成好了，但导出目录写入失败，换个目录试试？')
    notify(e.detail?.export_error || '自动保存失败，请检查导出目录。', { name: '更改目录', run: pickExportFolder })
    void refreshExportSettings()
  })
}

// Initialize theme immediately (theme-boot.js already did it before first paint; keep in sync).
applyTheme(localStorage.getItem(THEME_KEY) || 'light')
installUpstreamResilience()

function openClosePrompt(info = {}) {
  let dlg = document.getElementById('gemini-close-modal')
  if (!dlg) {
    dlg = document.createElement('dialog')
    dlg.id = 'gemini-close-modal'
    dlg.className = 'gemini-close-modal'
    document.body.appendChild(dlg)
  }
  if (dlg.open) dlg.close()

  const busyMsg = info.synthesizing
    ? '当前有配音任务正在生成中！选择「最小化至托盘」可在后台继续合成并自动导出。'
    : info.installing
      ? '当前正在执行安装或更新任务，选择「最小化至托盘」可在后台继续完成。'
      : ''

  let choice = 'tray'
  dlg.innerHTML = `
    <div class="modal-head">
      <h2 id="gemini-close-title">✦ 关闭 HachiMic 配音工作室</h2>
      <button type="button" class="tool" id="gemini-close-x" aria-label="取消" title="取消">×</button>
    </div>
    <div class="modal-body">
      ${busyMsg ? `<div class="gemini-warn-box" style="margin-bottom:12px">⚠ ${escape(busyMsg)}</div>` : ''}
      <div class="gemini-close-options" role="radiogroup" aria-labelledby="gemini-close-title">
        <button type="button" class="gemini-close-choice selected" data-choice="tray" role="radio" aria-checked="true">
          <span class="gemini-close-radio" aria-hidden="true"></span>
          <div class="gemini-close-copy">
            <div class="gemini-close-row">
              <strong>最小化至托盘</strong>
              <span class="gemini-profile-tag rec">推荐</span>
            </div>
            <p>隐藏到右下角系统托盘，后台继续生成配音并自动保存，点击托盘图标即可恢复窗口。</p>
          </div>
        </button>
        <button type="button" class="gemini-close-choice" data-choice="exit" role="radio" aria-checked="false">
          <span class="gemini-close-radio" aria-hidden="true"></span>
          <div class="gemini-close-copy">
            <div class="gemini-close-row">
              <strong>退出应用</strong>
            </div>
            <p>彻底关闭客户端并释放本地端口、内存与显存占用。</p>
          </div>
        </button>
      </div>
      <label class="gemini-close-remember">
        <input type="checkbox" id="gemini-close-remember">
        <span>记住我的选择，下次不再提示</span>
      </label>
      <p class="gemini-close-tip">随时可在右下角系统托盘右键菜单 →「点关闭(×)时」重新修改。</p>
      <div class="actions end" style="margin-top:16px">
        <button type="button" class="light" id="gemini-close-cancel">取消</button>
        <button type="button" class="primary" id="gemini-close-ok">最小化至托盘</button>
      </div>
    </div>`

  const okBtn = dlg.querySelector('#gemini-close-ok')
  const rememberEl = dlg.querySelector('#gemini-close-remember')
  const choices = [...dlg.querySelectorAll('.gemini-close-choice')]

  const selectChoice = val => {
    choice = val
    choices.forEach(btn => {
      const active = btn.dataset.choice === choice
      btn.classList.toggle('selected', active)
      btn.setAttribute('aria-checked', String(active))
    })
    okBtn.textContent = choice === 'tray' ? '最小化至托盘' : '退出应用'
    okBtn.classList.toggle('danger', choice === 'exit')
  }

  const submit = async () => {
    okBtn.disabled = true
    const remember = rememberEl.checked
    dlg.close()
    try {
      if (window.pywebview?.api?.close_decision) {
        await window.pywebview.api.close_decision(choice, remember)
      }
    } catch (err) {
      notify(err?.message || '操作失败')
    }
  }

  choices.forEach(btn => {
    btn.onclick = () => selectChoice(btn.dataset.choice)
    btn.ondblclick = () => { selectChoice(btn.dataset.choice); void submit() }
  })
  dlg.querySelector('#gemini-close-x').onclick = () => dlg.close()
  dlg.querySelector('#gemini-close-cancel').onclick = () => dlg.close()
  okBtn.onclick = () => void submit()
  dlg.onclick = e => {
    if (e.target !== dlg) return
    const r = dlg.getBoundingClientRect()
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dlg.close()
  }

  dlg.showModal()
  okBtn.focus()
}

window.__hachimicAskClose = openClosePrompt

// Mount once HachiMic renders the masthead. The observer stays alive so that if the masthead is
// (re)rendered later — e.g. a slow first boot — the ribbon is re-attached instead of vanishing.
const masthead = document.getElementById('masthead')
if (masthead) {
  const ensure = () => { if (masthead.querySelector('.top') && !document.getElementById('gemini-export-bar')) mountExportBar() }
  new MutationObserver(ensure).observe(masthead, { childList: true })
  ensure()
}
mountMascot()

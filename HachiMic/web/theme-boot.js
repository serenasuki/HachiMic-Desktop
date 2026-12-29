// Classic (non-module, render-blocking) script: apply the saved theme before first paint so
// 「深空星夜」 users never see a white flash. Must stay tiny and dependency-free (CSP: script-src 'self').
(function () {
  try {
    var t = localStorage.getItem('hachimic_gemini_theme') === 'night' ? 'night' : 'light'
    document.documentElement.dataset.theme = t
    if (window.pywebview || /pywebview|Edg\//.test(navigator.userAgent)) document.documentElement.classList.add('desktop')
  } catch (e) {
    document.documentElement.dataset.theme = 'light'
  }
})()

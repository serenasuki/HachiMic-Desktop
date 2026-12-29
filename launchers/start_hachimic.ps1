# Portable launcher: resolves everything relative to this file (works on any drive / PC).
$base = Split-Path -Parent $PSScriptRoot
$pyw = Join-Path $base "venv-qwen\Scripts\pythonw.exe"
$client = Join-Path $base "client\hachimic_desktop.py"
if (-not (Test-Path $pyw)) {
    # Fresh device: run the one-click hardware check & installer instead.
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $base "installer\bootstrap.ps1")
    exit
}
Start-Process -FilePath $pyw -ArgumentList "`"$client`"" -WorkingDirectory (Join-Path $base "HachiMic")
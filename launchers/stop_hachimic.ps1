# Stops only the HachiMic Desktop Client and local studio server (port 8794).
$base = Split-Path -Parent $PSScriptRoot
Get-CimInstance Win32_Process | Where-Object {
    $_.Name -like "python*" -and ($_.CommandLine -like "*hachimic_desktop.py*" -or $_.CommandLine -like "*studio.server*")
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500
if (-not (Get-NetTCPConnection -LocalPort 8794 -State Listen -ErrorAction SilentlyContinue)) {
    Remove-Item -Force (Join-Path $base "hachimic-home\control") -ErrorAction SilentlyContinue
}
Write-Host "HachiMic stopped." -ForegroundColor Green
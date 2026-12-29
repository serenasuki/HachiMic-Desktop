$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$Host.UI.RawUI.WindowTitle = "HachiMic Setup Bootstrap"
# Older Windows 10 builds default to TLS 1.0 in PowerShell 5.1 -> GitHub/PyPI downloads fail.
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is 10x faster without the progress bar

$root = Split-Path -Parent $PSScriptRoot
$uvDir = Join-Path $root "tools\uv"
$uvExe = Join-Path $uvDir "uv.exe"
$venv = Join-Path $root "venv-qwen"
$pyExe = Join-Path $venv "Scripts\python.exe"
$pywExe = Join-Path $venv "Scripts\pythonw.exe"
$wizard = Join-Path $root "installer\setup_gui.py"
$logDir = Join-Path $root "hachimic-home\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$env:UV_PYTHON_INSTALL_DIR = Join-Path $root "tools\python"
$env:UV_CACHE_DIR = Join-Path $root "tools\uv-cache"

function Fail($msg) {
    Write-Host ""
    Write-Host "[X] $msg" -ForegroundColor Red
    Write-Host "    Please check your network / antivirus, then double-click the .bat again." -ForegroundColor Gray
    Read-Host "Press Enter to exit"
    exit 1
}

function Get-File($urls, $out) {
    foreach ($u in $urls) {
        try {
            Write-Host "    -> $u" -ForegroundColor DarkGray
            Invoke-WebRequest -Uri $u -OutFile $out -UseBasicParsing -TimeoutSec 120
            if ((Test-Path $out) -and ((Get-Item $out).Length -gt 1MB)) { return $true }
        } catch { Write-Host "       failed: $($_.Exception.Message)" -ForegroundColor DarkYellow }
    }
    return $false
}

Write-Host "==========================================================" -ForegroundColor Magenta
Write-Host "  HachiMic - Fresh-Device Setup Bootstrapper" -ForegroundColor Magenta
Write-Host "  Working folder: $root" -ForegroundColor Gray
Write-Host "==========================================================" -ForegroundColor Magenta

if (-not [Environment]::Is64BitOperatingSystem) { Fail "HachiMic needs 64-bit Windows 10/11." }
if ($root -match "[^\x00-\x7F]") {
    Write-Host "[!] Folder path contains non-ASCII characters. It usually works, but if setup fails," -ForegroundColor Yellow
    Write-Host "    move the folder to a simple path such as D:\HachiMic and try again." -ForegroundColor Yellow
}

# --- WebView2 runtime (needed by the setup wizard and the desktop client window) -------------
$wv2Keys = @(
    "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    "HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
)
$hasWv2 = $false
foreach ($k in $wv2Keys) {
    $pv = (Get-ItemProperty -Path $k -Name pv -ErrorAction SilentlyContinue).pv
    if ($pv -and $pv -ne "0.0.0.0") { $hasWv2 = $true; break }
}
if (-not $hasWv2) {
    Write-Host "[0/3] Installing Microsoft WebView2 Runtime (one-time, ~2 MB bootstrapper)..." -ForegroundColor Yellow
    $wv2 = Join-Path $env:TEMP "MicrosoftEdgeWebview2Setup.exe"
    try {
        Invoke-WebRequest -Uri "https://go.microsoft.com/fwlink/p/?LinkId=2124703" -OutFile $wv2 -UseBasicParsing -TimeoutSec 120
        Start-Process -FilePath $wv2 -ArgumentList "/silent /install" -Wait
    } catch { Write-Host "    WebView2 auto-install failed; please install it from microsoft.com/edge/webview2" -ForegroundColor DarkYellow }
}

# --- Microsoft VC++ 2015-2022 x64 Redistributable (needed by PyTorch / onnxruntime) ----------
$sys32 = Join-Path $env:SystemRoot "System32"
$hasVc = (Test-Path (Join-Path $sys32 "vcruntime140.dll")) -and `
         (Test-Path (Join-Path $sys32 "vcruntime140_1.dll")) -and `
         (Test-Path (Join-Path $sys32 "msvcp140.dll"))
if (-not $hasVc) {
    Write-Host "[0/3] Installing Microsoft VC++ 2015-2022 x64 Runtime (~25 MB, UAC prompt may appear)..." -ForegroundColor Yellow
    $vc = Join-Path $env:TEMP "vc_redist.x64.exe"
    try {
        Invoke-WebRequest -Uri "https://aka.ms/vs/17/release/vc_redist.x64.exe" -OutFile $vc -UseBasicParsing -TimeoutSec 120
        Start-Process -FilePath $vc -ArgumentList "/install /passive /norestart" -Verb RunAs -Wait
        Remove-Item -Force $vc -ErrorAction SilentlyContinue
    } catch {
        Write-Host "    VC++ auto-install skipped or failed; setup wizard will retry if needed." -ForegroundColor DarkYellow
    }
}

# --- uv (GitHub first, then the sha256-pinned wheel on PyPI / Tsinghua mirror) ---------------
if (-not (Test-Path $uvExe)) {
    Write-Host "[1/3] Downloading standalone uv package manager..." -ForegroundColor Yellow
    New-Item -ItemType Directory -Force -Path $uvDir | Out-Null
    $zip = Join-Path $uvDir "uv.zip"
    if (Get-File @("https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip") $zip) {
        Expand-Archive -Path $zip -DestinationPath $uvDir -Force
    }
    Remove-Item -Force $zip -ErrorAction SilentlyContinue
    if (-not (Test-Path $uvExe)) {
        $cat = Get-Content (Join-Path $root "HachiMic\studio\catalog.json") -Raw -Encoding UTF8 | ConvertFrom-Json
        $whl = Join-Path $uvDir "uv.whl.zip"
        $urls = @($cat.uv.url, ($cat.uv.url -replace "https://files.pythonhosted.org/", "https://pypi.tuna.tsinghua.edu.cn/"))
        if (Get-File $urls $whl) {
            if ((Get-FileHash $whl -Algorithm SHA256).Hash.ToLower() -eq $cat.uv.sha256) {
                Add-Type -AssemblyName System.IO.Compression.FileSystem
                $z = [IO.Compression.ZipFile]::OpenRead($whl)
                $entry = $z.Entries | Where-Object { $_.Name -eq "uv.exe" } | Select-Object -First 1
                if ($entry) { [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $uvExe, $true) }
                $z.Dispose()
            } else { Write-Host "    uv wheel checksum mismatch, discarded." -ForegroundColor DarkYellow }
        }
        Remove-Item -Force $whl -ErrorAction SilentlyContinue
    }
    if (-not (Test-Path $uvExe)) { Fail "Could not download uv." }
}

# --- isolated Python 3.12 --------------------------------------------------------------------
if (-not (Test-Path $pyExe)) {
    Write-Host "[2/3] Preparing isolated Python 3.12 runtime..." -ForegroundColor Yellow
    & $uvExe venv $venv --python 3.12 --seed
    if ($LASTEXITCODE -ne 0) {
        Write-Host "    GitHub unreachable, retrying through npmmirror..." -ForegroundColor DarkYellow
        Remove-Item -Recurse -Force $venv -ErrorAction SilentlyContinue
        $env:UV_PYTHON_INSTALL_MIRROR = "https://registry.npmmirror.com/-/binary/python-build-standalone"
        & $uvExe venv $venv --python 3.12 --seed
        if ($LASTEXITCODE -ne 0) { Fail "Failed to create Python 3.12 environment." }
    }
}

# --- pywebview (official PyPI, then CN mirrors) ----------------------------------------------
& $pyExe -c "import webview" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[3/3] Installing lightweight desktop UI runtime (pywebview)..." -ForegroundColor Yellow
    $ok = $false
    foreach ($idx in @("", "https://pypi.tuna.tsinghua.edu.cn/simple", "https://mirrors.aliyun.com/pypi/simple")) {
        if ($idx) { & $uvExe pip install --python $pyExe pywebview --index-url $idx } else { & $uvExe pip install --python $pyExe pywebview }
        if ($LASTEXITCODE -eq 0) { $ok = $true; break }
    }
    if (-not $ok) { Fail "Failed to install pywebview." }
}

Write-Host "Launching HachiMic Hardware Check & Setup Wizard..." -ForegroundColor Green
Start-Process -FilePath $pywExe -ArgumentList "`"$wizard`"" -WorkingDirectory $root
Start-Sleep -Seconds 2

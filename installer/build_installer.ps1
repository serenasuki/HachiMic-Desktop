# One-click build script: builds native HachiMic配音工作室.exe + Inno Setup installer exe
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "[1/2] Building native launcher exe..." -ForegroundColor Cyan
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "build_exe.ps1")

$isccCandidates = @(
    (Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) }

$iscc = $isccCandidates | Select-Object -First 1
if (-not $iscc) {
    throw "Inno Setup 6 (ISCC.exe) not found. Install via: winget install JRSoftware.InnoSetup --scope user"
}

Write-Host "[2/2] Compiling Inno Setup installer via $iscc ..." -ForegroundColor Cyan
$iss = Join-Path $PSScriptRoot "HachiMicSetup.iss"
& $iscc $iss
if ($LASTEXITCODE -ne 0) { throw "ISCC failed with exit code $LASTEXITCODE" }

$out = Join-Path $root "dist\HachiMic配音工作室_安装程序.exe"
$mb = [math]::Round((Get-Item $out).Length / 1MB, 2)
Write-Host "Built installer: $out ($mb MB)" -ForegroundColor Green

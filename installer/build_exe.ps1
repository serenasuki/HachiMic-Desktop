# Compile the native zero-console Windows launcher executable: HachiMic配音工作室.exe
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$csc = Get-ChildItem "$env:SystemRoot\Microsoft.NET\Framework64\v4*\csc.exe" | Sort-Object FullName -Descending | Select-Object -First 1
if (-not $csc) { throw "Could not find .NET Framework csc.exe" }

$src = Join-Path $PSScriptRoot "launcher.cs"
$ico = Join-Path $root "client\app_icon.ico"
if (-not (Test-Path $ico)) { $ico = Join-Path $root "client\gemini_app.ico" }
$outExe = Join-Path $root "HachiMic配音工作室.exe"

& $csc.FullName /nologo /target:winexe /optimize+ /utf8output `
    "/win32icon:$ico" `
    /r:System.Windows.Forms.dll `
    "/out:$outExe" `
    "$src"

if ($LASTEXITCODE -ne 0 -or -not (Test-Path $outExe)) {
    throw "csc.exe build failed (exit $LASTEXITCODE)"
}
$sizeKb = [math]::Round((Get-Item $outExe).Length / 1KB, 1)
Write-Host "Built native launcher: $outExe ($sizeKb KB)" -ForegroundColor Green

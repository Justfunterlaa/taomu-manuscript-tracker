<#
.SYNOPSIS
    Build the standalone Windows desktop package for Taomu Manuscript Tracker.
#>
param(
    [string]$Version = "1.0.0"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "==> Verifying brand assets..."
if (-not (Test-Path "$Root\assets\taomu.ico")) {
    python "$Root\scripts\generate_brand_assets.py"
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate brand assets" }
}

Write-Host "==> Running unit tests..."
$env:PYTHONPATH = "$Root\src"
python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw "Unit tests failed" }

Write-Host "==> Building Windows package via PyInstaller..."
python -m PyInstaller `
    --noconfirm `
    --clean `
    --noupx `
    --onedir `
    --windowed `
    --name "TaomuManuscriptTracker" `
    --icon "$Root\assets\taomu.ico" `
    --paths "$Root\src" `
    --add-data "$Root\assets;assets" `
    --collect-all "playwright" `
    --hidden-import "PyQt6.QtNetwork" `
    --exclude-module "patchright" `
    --exclude-module "tkinter" `
    --exclude-module "matplotlib" `
    --exclude-module "scipy" `
    --exclude-module "numpy" `
    --exclude-module "pandas" `
    "$Root\scripts\run_app.py"
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$DistDir = "$Root\dist\TaomuManuscriptTracker"
Copy-Item -Force "$Root\LICENSE" "$DistDir\LICENSE"
if (Test-Path "$Root\README.md") {
    Copy-Item -Force "$Root\README.md" "$DistDir\README.md"
}

$ZipPath = "$Root\dist\TaomuManuscriptTracker-v$Version-win64.zip"
if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
Write-Host "==> Creating portable release archive: $ZipPath"
Compress-Archive -Path "$DistDir\*" -DestinationPath $ZipPath -CompressionLevel Optimal

Write-Host "==> Build completed successfully."
Write-Host "    Executable: $DistDir\TaomuManuscriptTracker.exe"
Write-Host "    Archive:    $ZipPath"

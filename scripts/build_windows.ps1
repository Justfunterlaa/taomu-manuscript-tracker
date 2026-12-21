<#
.SYNOPSIS
    Build the standalone Windows desktop package for Taomu Manuscript Tracker.
#>
param(
    [string]$Version = "1.3.1"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "==> Verifying brand and publisher logo assets..."
if (-not (Test-Path "$Root\assets\taomu.ico")) {
    python "$Root\scripts\generate_brand_assets.py"
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate brand assets" }
}
if (-not (Test-Path "$Root\assets\publishers\ieee_portal.png")) {
    python "$Root\scripts\generate_publisher_logos.py"
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate publisher logos" }
}

Write-Host "==> Running unit tests..."
$env:PYTHONPATH = "$Root\src"
python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw "Unit tests failed" }

$DistDir = "$Root\dist\TaomuManuscriptTracker"
$SavedData = "$Root\build\_preserved_data"
if (Test-Path $SavedData) { Remove-Item -Recurse -Force $SavedData }
if (Test-Path "$DistDir\data") {
    Write-Host "==> Preserving existing local data directory..."
    New-Item -ItemType Directory -Force -Path (Split-Path $SavedData) | Out-Null
    Move-Item -Force "$DistDir\data" $SavedData
}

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
if ($LASTEXITCODE -ne 0) {
    if (Test-Path $SavedData) {
        New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
        Move-Item -Force $SavedData "$DistDir\data"
    }
    throw "PyInstaller build failed"
}

Copy-Item -Force "$Root\LICENSE" "$DistDir\LICENSE"
if (Test-Path "$Root\README.md") {
    Copy-Item -Force "$Root\README.md" "$DistDir\README.md"
}

$ZipPath = "$Root\dist\TaomuManuscriptTracker-v$Version-win64.zip"
if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
Write-Host "==> Creating portable release archive: $ZipPath"
Compress-Archive -Path "$DistDir\*" -DestinationPath $ZipPath -CompressionLevel Optimal

if (Test-Path $SavedData) {
    Write-Host "==> Restoring preserved local data directory..."
    Move-Item -Force $SavedData "$DistDir\data"
}

Write-Host "==> Build completed successfully."
Write-Host "    Executable: $DistDir\TaomuManuscriptTracker.exe"
Write-Host "    Archive:    $ZipPath"

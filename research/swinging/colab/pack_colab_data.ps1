# Pack local parquet + v2 manifest for Google Colab upload.
# Usage: .\pack_colab_data.ps1
# Upload jacksparrow_colab_data.zip to Colab /content/ or extract to Drive.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$Data = Join-Path $Root "data\swinging"
$Staging = Join-Path $env:TEMP "jacksparrow_colab_staging"
$Zip = Join-Path $Root "jacksparrow_colab_data.zip"

if (Test-Path $Staging) { Remove-Item -Recurse -Force $Staging }
New-Item -ItemType Directory -Path $Staging | Out-Null

$btc = Join-Path $Data "BTCUSD"
foreach ($res in @("5m", "15m", "1h", "4h")) {
    $src = Join-Path $btc "$res\ohlcv.parquet"
    if (-not (Test-Path $src)) { throw "Missing $src" }
    $dest = Join-Path $Staging "BTCUSD\$res"
    New-Item -ItemType Directory -Path $dest -Force | Out-Null
    Copy-Item $src $dest
}

$fundSrc = Join-Path $btc "funding\funding.parquet"
if (Test-Path $fundSrc) {
    $fundDest = Join-Path $Staging "BTCUSD\funding"
    New-Item -ItemType Directory -Path $fundDest -Force | Out-Null
    Copy-Item $fundSrc $fundDest
}

$manifestSrc = Join-Path $Data "reports\v2_sim_corrected\tcp_split_manifest.json"
if (-not (Test-Path $manifestSrc)) { throw "Missing $manifestSrc — run tcp_baseline_splits --out-dir v2_sim_corrected" }
$manifestDest = Join-Path $Staging "reports\v2_sim_corrected"
New-Item -ItemType Directory -Path $manifestDest -Force | Out-Null
Copy-Item $manifestSrc $manifestDest

$Py = Join-Path $PSScriptRoot "pack_colab_data.py"
python $Py
Write-Host "Created $Zip"
Write-Host "Upload to Colab: Files -> upload -> /content/jacksparrow_colab_data.zip"
Write-Host "Or copy BTCUSD + reports to Google Drive and use the notebook Drive mount cell."
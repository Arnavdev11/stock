# StockLens News Admin - removes the app, its Python environment and the shortcuts.
# Your private data folder (%USERPROFILE%\StockLensNewsAdmin: the encrypted database and backups) is NOT deleted.

$ErrorActionPreference = "Stop"
$Root    = Join-Path $env:LOCALAPPDATA "StockLensNewsAdmin"
$DataDir = Join-Path $env:USERPROFILE "StockLensNewsAdmin"

foreach ($place in @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("StartMenu")) "Programs"))) {
    $lnk = Join-Path $place "StockLens News Admin.lnk"
    if (Test-Path $lnk) { Remove-Item -Force $lnk }
}
if (Test-Path $Root) { Remove-Item -Recurse -Force $Root }
Write-Host "The app and its shortcuts were removed." -ForegroundColor Green
Write-Host "Your encrypted data and backups are still in $DataDir. Delete that folder yourself only if you no longer need them."

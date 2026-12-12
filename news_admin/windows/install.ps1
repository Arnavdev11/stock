# StockLens News Admin - installer for one Windows user (no administrator rights needed).
#
# What it does:
#   1. checks that Python 3.11 or newer is installed (free, from python.org; the "py" launcher must be available);
#   2. copies the app to   %LOCALAPPDATA%\StockLensNewsAdmin\app
#   3. creates a private Python environment in %LOCALAPPDATA%\StockLensNewsAdmin\venv and installs the one extra package,
#      'cryptography' (free, open source; pinned in requirements.txt). This download from PyPI is the ONLY network use, and it
#      happens here, during installation - the app itself never connects anywhere;
#   4. creates the private data folder %USERPROFILE%\StockLensNewsAdmin, readable only by you (and Windows itself), and puts the
#      public NSE stock directory there if none is present;
#   5. puts a "StockLens News Admin" shortcut on your desktop and in the Start menu.
# Running it again updates the app and keeps your data.

$ErrorActionPreference = "Stop"
$Here     = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root     = Join-Path $env:LOCALAPPDATA "StockLensNewsAdmin"
$AppDir   = Join-Path $Root "app"
$Venv     = Join-Path $Root "venv"
$DataDir  = Join-Path $env:USERPROFILE "StockLensNewsAdmin"
$Source   = Join-Path $Here "app\news_admin"

function Say($text) { Write-Host $text -ForegroundColor Cyan }
function Fail($text) { Write-Host ""; Write-Host $text -ForegroundColor Red; exit 1 }

Say "StockLens News Admin - installing for $env:USERNAME"

if (-not (Test-Path (Join-Path $Source "__main__.py"))) { Fail "The app files are missing next to this installer (expected app\news_admin). Unzip the whole package first." }

# 1. Python (the "py" launcher from python.org, or "python" on the PATH)
$PyExe = $null; $PyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) { $PyExe = "py"; $PyArgs = @("-3") }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $PyExe = "python" }
if (-not $PyExe) { Fail "Python is not installed. Install Python 3.12 or newer from https://www.python.org/downloads/windows/ (keep 'py launcher' ticked), then run this again." }
$ver = & $PyExe @PyArgs -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0 -or -not $ver) { Fail "Python could not be started. Install Python 3.12 or newer from python.org, then run this again." }
$parts = $ver.Trim().Split(".")
if ([int]$parts[0] -lt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -lt 11)) { Fail "Python $ver is too old. Install Python 3.12 or newer from python.org, then run this again." }
Say "Python $ver found."

# 2. App files (replaced on every install; data is elsewhere)
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
$Target = Join-Path $AppDir "news_admin"
if (Test-Path $Target) { Remove-Item -Recurse -Force $Target }
New-Item -ItemType Directory -Force -Path $Target | Out-Null
Get-ChildItem -Path $Source -File | Where-Object { $_.Extension -in ".py", ".json" } | Copy-Item -Destination $Target
Say "App copied to $Target"

# 3. Private Python environment + cryptography
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
    & $PyExe @PyArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the Python environment in $Venv." }
}
$VPy  = Join-Path $Venv "Scripts\python.exe"
$VPyw = Join-Path $Venv "Scripts\pythonw.exe"
Say "Installing the encryption package (one-time download from PyPI)..."
& $VPy -m pip install --disable-pip-version-check --no-input --quiet --only-binary=:all: -r (Join-Path $Here "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "Could not install 'cryptography'. Check the internet connection for this one step and run the installer again." }
& $VPy -c "import cryptography.hazmat.primitives.ciphers.aead as a; print('cryptography ok')"
if ($LASTEXITCODE -ne 0) { Fail "The encryption package did not load." }

# 4. Private data folder, readable only by this user and SYSTEM
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$me = "$env:USERDOMAIN\$env:USERNAME"
& icacls $DataDir /inheritance:r /grant:r "${me}:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "Warning: could not restrict access to $DataDir; it keeps the default permissions of your user folder." -ForegroundColor Yellow }
$Dir = Join-Path $DataDir "stock_directory.json"
$Bundled = Join-Path $Here "stock_directory.json"
if (-not (Test-Path $Dir) -and (Test-Path $Bundled)) { Copy-Item $Bundled $Dir; Say "Stock directory copied to the data folder." }

# 5. Shortcuts (desktop + Start menu)
$shell = New-Object -ComObject WScript.Shell
$places = @([Environment]::GetFolderPath("Desktop"), (Join-Path ([Environment]::GetFolderPath("StartMenu")) "Programs"))
foreach ($place in $places) {
    $lnk = $shell.CreateShortcut((Join-Path $place "StockLens News Admin.lnk"))
    $lnk.TargetPath = $VPyw
    $lnk.Arguments = "-m news_admin"
    $lnk.WorkingDirectory = $AppDir
    $lnk.Description = "StockLens News Admin (private, this computer only)"
    $lnk.IconLocation = "$env:SystemRoot\System32\imageres.dll,109"
    $lnk.Save()
}
Say "Shortcut 'StockLens News Admin' added to the desktop and Start menu."
Write-Host ""
Write-Host "Done. Double-click 'StockLens News Admin' on the desktop." -ForegroundColor Green
Write-Host "The first start opens a setup page in your browser where you choose the admin password."
Write-Host "Private data: $DataDir"

# StockLens News Admin - installer for one Windows user (no administrator rights needed).
#
# Order of steps (the installer stops at the first failure, before anything later is done):
#   1. checks that 64-bit Python 3.12 or newer is installed (free, from python.org);
#   2. creates the private data folder %USERPROFILE%\StockLensNewsAdmin if it is missing and restricts it to you and SYSTEM.
#      If the restriction cannot be applied AND verified, installation STOPS here: nothing is installed or changed after it;
#   3. replaces ONLY the app code folder %LOCALAPPDATA%\StockLensNewsAdmin\app\news_admin;
#   4. creates the app's own Python environment (%LOCALAPPDATA%\StockLensNewsAdmin\venv) if missing and installs exactly the
#      packages in requirements.txt: pinned versions, binary wheels only, every file checked against the SHA-256 hashes published
#      on PyPI (pip --require-hashes). This one download from PyPI is the ONLY network use; the app itself never connects anywhere;
#   5. creates or updates the "StockLens News Admin" shortcuts on the desktop and in the Start menu.
#
# What it never does: delete or change anything in the data folder (encrypted database, backups, logs); read, list, open or upload
# personal files; change system settings, the firewall, the execution policy for the machine, or other users' folders.
# The only thing it removes is the previous copy of the app code (step 3) - never the data folder.

$ErrorActionPreference = "Stop"
$Here     = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root     = Join-Path $env:LOCALAPPDATA "StockLensNewsAdmin"
$AppDir   = Join-Path $Root "app"
$Venv     = Join-Path $Root "venv"
$DataDir  = Join-Path $env:USERPROFILE "StockLensNewsAdmin"
$Source   = Join-Path $Here "app\news_admin"
$MinMajor = 3
$MinMinor = 12

function Say($text) { Write-Host $text -ForegroundColor Cyan }
function Fail($text) { Write-Host ""; Write-Host $text -ForegroundColor Red; Write-Host "Installation stopped. Nothing after this step was done."; exit 1 }

Say "StockLens News Admin - installing for $env:USERNAME"

if (-not (Test-Path (Join-Path $Source "__main__.py"))) { Fail "The app files are missing next to this installer (expected app\news_admin). Unzip the whole package first." }
if (-not (Test-Path (Join-Path $Here "requirements.txt"))) { Fail "requirements.txt is missing next to this installer. Unzip the whole package first." }

# ---------------------------------------------------------------------------------------------------- 1. Python
$PyExe = $null; $PyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) { $PyExe = "py"; $PyArgs = @("-3") }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $PyExe = "python" }
if (-not $PyExe) { Fail "Python is not installed. Install 64-bit Python $MinMajor.$MinMinor or newer from https://www.python.org/downloads/windows/ (keep 'py launcher' ticked), then run this again." }
$info = & $PyExe @PyArgs -c "import sys, struct; print('%d %d %d' % (sys.version_info[0], sys.version_info[1], struct.calcsize('P') * 8))"
if ($LASTEXITCODE -ne 0 -or -not $info) { Fail "Python could not be started. Install 64-bit Python $MinMajor.$MinMinor or newer from python.org, then run this again." }
$major, $minor, $bits = $info.Trim().Split(" ") | ForEach-Object { [int]$_ }
if ($major -lt $MinMajor -or ($major -eq $MinMajor -and $minor -lt $MinMinor)) { Fail "Python $major.$minor is too old. Install 64-bit Python $MinMajor.$MinMinor or newer from python.org, then run this again." }
if ($bits -ne 64) { Fail "This is 32-bit Python. The encryption package is only published for 64-bit Windows Python. Install the 64-bit Python $MinMajor.$MinMinor or newer from python.org." }
Say "Python $major.$minor (64-bit) found."

# ---------------------------------------------------------------------------------------------------- 2. Private data folder (fail-safe)
# Created if missing; existing contents are never touched. Access: this user and SYSTEM only, inheritance removed.
$mySid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$systemSid = "S-1-5-18"
if (-not (Test-Path $DataDir)) { New-Item -ItemType Directory -Path $DataDir | Out-Null }
& icacls $DataDir /inheritance:r /grant:r "*${mySid}:(OI)(CI)F" "*${systemSid}:(OI)(CI)F" | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "Could not restrict access to $DataDir (icacls exit code $LASTEXITCODE). The folder must be private before the app is installed." }
# Verify what Windows actually applied: inheritance off, and every allow rule belongs to this user or SYSTEM.
try {
    $acl = Get-Acl -Path $DataDir
    $rules = @($acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]))
    $others = @($rules | Where-Object { $_.AccessControlType -eq "Allow" -and $_.IdentityReference.Value -notin @($mySid, $systemSid) })
    $mine = @($rules | Where-Object { $_.AccessControlType -eq "Allow" -and $_.IdentityReference.Value -eq $mySid })
    $protected = $acl.AreAccessRulesProtected
} catch { Fail "Could not verify the permissions of $DataDir ($($_.Exception.Message)). Installation stopped to keep the data private." }
if (-not $protected) { Fail "Access to $DataDir still inherits from the parent folder. Installation stopped to keep the data private." }
if ($others.Count -gt 0) { Fail "Other accounts still have access to $DataDir ($(($others | ForEach-Object { $_.IdentityReference.Value }) -join ', ')). Installation stopped to keep the data private." }
if ($mine.Count -eq 0) { Fail "Your account has no access rule on $DataDir after the change. Installation stopped." }
Say "Private data folder ready: $DataDir (you and SYSTEM only)."

# ---------------------------------------------------------------------------------------------------- 3. App code (the only folder replaced)
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
$Target = Join-Path $AppDir "news_admin"
if (-not $Target.StartsWith($Root + "\")) { Fail "Unexpected app folder path: $Target" }
if (Test-Path -LiteralPath $Target) { Remove-Item -Recurse -Force -LiteralPath $Target }
New-Item -ItemType Directory -Force -Path $Target | Out-Null
Get-ChildItem -LiteralPath $Source -File | Where-Object { $_.Extension -in ".py", ".json" } | Copy-Item -Destination $Target
Say "App copied to $Target"

# ---------------------------------------------------------------------------------------------------- 4. Private Python environment + hash-checked packages
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
    & $PyExe @PyArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the Python environment in $Venv." }
}
$VPy  = Join-Path $Venv "Scripts\python.exe"
$VPyw = Join-Path $Venv "Scripts\pythonw.exe"
Say "Installing the encryption package (one-time download from PyPI, checked against published SHA-256 hashes)..."
& $VPy -m pip install --disable-pip-version-check --no-input --quiet --require-hashes --only-binary=:all: --no-cache-dir -r (Join-Path $Here "requirements.txt")
if ($LASTEXITCODE -ne 0) { Fail "Could not install the pinned encryption package. Check the internet connection for this one step and run the installer again. (A hash mismatch also stops here.)" }
& $VPy -c "import cryptography, cryptography.hazmat.primitives.ciphers.aead; assert cryptography.__version__ == '51.0.1', cryptography.__version__; print('cryptography', cryptography.__version__)"
if ($LASTEXITCODE -ne 0) { Fail "The encryption package did not load or is not the pinned version." }

# Public NSE symbol list: copied only when the data folder has none (an existing one is never replaced).
$Dir = Join-Path $DataDir "stock_directory.json"
$Bundled = Join-Path $Here "stock_directory.json"
if (-not (Test-Path -LiteralPath $Dir) -and (Test-Path -LiteralPath $Bundled)) { Copy-Item -LiteralPath $Bundled -Destination $Dir; Say "Stock directory copied to the data folder." }

# ---------------------------------------------------------------------------------------------------- 5. Shortcuts (desktop + Start menu)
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

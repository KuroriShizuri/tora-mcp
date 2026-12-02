# One-click setup for a fresh Windows machine (TORA MCP bridge).
#
# Run from an elevated PowerShell (Run as administrator — OCX
# registration needs admin) in the kit directory, e.g.:
#   cd C:\tora-test-kit
#   .\bridge\setup-windows.ps1
#
# What it does (the same steps the GitHub Actions proof runs):
#   1. Checks Python 3.10+ is installed and on PATH.
#   2. Copies the vendor files (tora.exe + 3 OCXs + msvbvm60.dll)
#      from .\vendor (or the kit root) to C:\tora-test.
#   3. Verifies tora.exe is the known 2006 build (sha256) before
#      anything runs it.
#   4. Registers the 3 OCXs with 32-bit regsvr32 (SysWOW64).
#   5. pip-installs the bridge dependencies (mcp, pywinauto, pillow).
#   6. Runs `python bridge\tora_cli.py status` -- it must print
#      "driver": "ready".
#
# It never downloads anything and never modifies tora.exe. If a
# step fails it stops loudly (no silent partial setup).
#
# Parameters:
#   -ToraDir    where TORA lives (default C:\tora-test)
#   -SourceDir  kit directory holding vendor/ + bridge/
#               (default: the directory this script's parent lives in,
#               i.e. the kit root when the script is in bridge\)

param(
    [string]$ToraDir = 'C:\tora-test',
    [string]$SourceDir = ''
)

$ErrorActionPreference = 'Stop'

if (-not $SourceDir) {
    # Script lives in <kit>\bridge\ -> kit root is one level up.
    $SourceDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
}
Write-Host "Kit source : $SourceDir"
Write-Host "TORA target: $ToraDir"

# 1. Python 3.10+ on PATH.
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    throw "python not found on PATH. Install Python 3.10+ from python.org (check 'Add python.exe to PATH'), then re-run this script."
}
$pyVer = & python --version 2>&1
Write-Host "Python: $pyVer"
$verNums = [regex]::Matches($pyVer, '\d+') | ForEach-Object { [int]$_.Value }
if ($verNums[0] -lt 3 -or ($verNums[0] -eq 3 -and $verNums[1] -lt 10)) {
    throw "Python 3.10+ required, found: $pyVer"
}

# Admin check (OCX registration needs it).
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    throw "Run this script as administrator (right-click PowerShell -> Run as administrator). OCX registration needs admin."
}

# 2. Locate the vendor files.
$vendorDir = Join-Path $SourceDir 'vendor'
if (-not (Test-Path (Join-Path $vendorDir 'tora.exe'))) {
    $vendorDir = $SourceDir  # flat kit layout: files next to bridge\
}
foreach ($f in 'tora.exe','COMDLG32.OCX','DBGRID32.OCX','MSFLXGRD.OCX','msvbvm60.dll') {
    if (-not (Test-Path (Join-Path $vendorDir $f))) {
        throw "Missing vendor file: $(Join-Path $vendorDir $f)"
    }
}
New-Item -ItemType Directory -Force -Path $ToraDir | Out-Null
Copy-Item (Join-Path $vendorDir 'tora.exe'), (Join-Path $vendorDir 'COMDLG32.OCX'), (Join-Path $vendorDir 'DBGRID32.OCX'), (Join-Path $vendorDir 'MSFLXGRD.OCX'), (Join-Path $vendorDir 'msvbvm60.dll') -Destination $ToraDir
Write-Host "Vendor files copied to $ToraDir"

# 3. Verify the binary is the known 2006 build before running it.
$hash = (Get-FileHash "$ToraDir\tora.exe" -Algorithm SHA256).Hash.ToLower()
if ($hash -ne '9a6e4f75fb820d8bf63d770a9c79f4717d1fc48ffba76940fc4dafa2320881fe') {
    throw "tora.exe sha256 mismatch: $hash (expected the 2006 build 9a6e4f75...0881fe)"
}
Write-Host "tora.exe sha256 OK (2006 build)"

# 4. Register the 3 OCXs with the 32-bit regsvr32.
$regsvr32 = 'C:\Windows\SysWOW64\regsvr32.exe'
if (-not (Test-Path $regsvr32)) {
    throw "32-bit regsvr32 not found at $regsvr32"
}
foreach ($ocx in 'COMDLG32.OCX','DBGRID32.OCX','MSFLXGRD.OCX') {
    $p = Start-Process -FilePath $regsvr32 -ArgumentList '/s', "`"$ToraDir\$ocx`"" -Wait -PassThru -NoNewWindow
    Write-Host "regsvr32 $ocx exit: $($p.ExitCode)"
    if ($p.ExitCode -ne 0) { throw "regsvr32 failed for $ocx (exit $($p.ExitCode))" }
}

# 5. Bridge dependencies.
& python -m pip install --upgrade "mcp>=2" pywinauto pillow
if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)" }

# 6. Sanity check: the driver must report ready.
$bridgeDir = Join-Path $SourceDir 'bridge'
if (-not (Test-Path (Join-Path $bridgeDir 'tora_cli.py'))) {
    throw "bridge\tora_cli.py not found under $SourceDir -- run this script from the kit root."
}
& python (Join-Path $bridgeDir 'tora_cli.py') status --tora-path "$ToraDir\tora.exe"
if ($LASTEXITCODE -ne 0) { throw "tora_cli.py status failed (exit $LASTEXITCODE)" }

Write-Host ""
Write-Host "Setup complete. TORA is ready at $ToraDir"
Write-Host "Try the end-to-end test:"
Write-Host "  python $bridgeDir\test_windows.py --tora-path $ToraDir\tora.exe"
Write-Host "PASS = exit 0, solution z=21, Exterior=3, Interior=1.5."

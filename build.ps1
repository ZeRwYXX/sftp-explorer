# Build SFTP Explorer: exe (PyInstaller), portable .zip and installer (Inno Setup)
# Usage: .\build.ps1   (requires Python 3.12, pip install -r requirements.txt, Inno Setup 6)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$version = (Select-String -Path "sftpx\__init__.py" -Pattern 'VERSION\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
Write-Host "== SFTP Explorer $version =="

# Python 3.12: $env:PYTHON, then the py launcher, then the default per-user install
$python = $env:PYTHON
if (-not $python -and (Get-Command py -ErrorAction SilentlyContinue)) { $python = (& py -3.12 -c "import sys;print(sys.executable)") }
if (-not $python) { $python = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" }
if (-not (Test-Path $python)) { throw "Python 3.12 not found (set `$env:PYTHON)" }
function Invoke-Py { & $python @args; if ($LASTEXITCODE) { throw "Failed: python $args" } }

Remove-Item build, dist -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "-> Icon"
Invoke-Py packaging\make_icon.py

Write-Host "-> PyInstaller"
Invoke-Py -m PyInstaller --noconfirm --clean --log-level WARN --windowed --name "SFTP Explorer" `
    --icon packaging\app.ico --add-data "ui;ui" main.py

Write-Host "-> Portable zip"
Compress-Archive -Path "dist\SFTP Explorer\*" -DestinationPath "dist\SFTP-Explorer-$version-portable.zip" -Force

Write-Host "-> Installer"
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
          "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found (winget install JRSoftware.InnoSetup)" }
& $iscc /Q "/DAppVersion=$version" packaging\setup.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }

Get-ChildItem dist -File | ForEach-Object { "{0,-45} {1,8:N1} MB" -f $_.Name, ($_.Length / 1MB) }

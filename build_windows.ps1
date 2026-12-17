# Build the PixelVerse Studio installer. Run on Windows 10/11 in PowerShell, from this folder:
#     powershell -ExecutionPolicy Bypass -File build_windows.ps1
# Needs: Python 3.11 (py launcher). Optional: Inno Setup 6 (iscc.exe) for the installer; without it you still get a portable zip.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw "Python 3.11 (with the py launcher) is required: https://www.python.org/downloads/" }
py -3.11 -m venv .buildenv
$py = ".buildenv\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements-app.txt pyinstaller
& $py -m PyInstaller --noconfirm PixelVerseStudio.spec
if (-not (Test-Path "dist\PixelVerseStudio\PixelVerseStudio.exe")) { throw "PyInstaller did not produce the exe" }
# smoke test: the frozen exe must be able to run its own command line
& "dist\PixelVerseStudio\PixelVerseStudio.exe" --cli --help | Select-Object -First 3
Compress-Archive -Force -Path "dist\PixelVerseStudio\*" -DestinationPath "dist\PixelVerseStudio-portable.zip"
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue)
if (-not $iscc) { $c = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"; if (Test-Path $c) { $iscc = $c } }
if ($iscc) { & $iscc "installer\PixelVerseStudio.iss"; if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed (exit $LASTEXITCODE): see the messages above" }; Write-Host "Installer: dist_installer\" }
else { Write-Host "Inno Setup not found: portable zip is dist\PixelVerseStudio-portable.zip. Install Inno Setup 6 and run again for Setup.exe." }
Write-Host "Not signed: Windows SmartScreen will warn on first run until the exe is code-signed with your studio's certificate."

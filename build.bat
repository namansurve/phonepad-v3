@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title PhonePad build
echo.
echo   PhonePad build - makes the installer in the dist folder
echo   Takes a few minutes the first time. Nothing gets installed on this PC
echo   except the build tools; PhonePad itself installs only when you run the setup.
echo.

where python >nul 2>nul || (echo Python isn't installed. Get it from python.org, tick "Add to PATH", then run this again. & goto :fail)

echo [1/5] Getting the build tool (uv), checked against a pinned hash...
python -m pip install --user --quiet --disable-pip-version-check --require-hashes -r packaging\build-tools.lock || goto :fail

echo [2/5] Making a clean Python 3.13 just for this build, packages checked against pinned hashes...
python -m uv venv .build-venv --python 3.13 --quiet --allow-existing || goto :fail
python -m uv pip sync --python .build-venv\Scripts\python.exe --require-hashes packaging\requirements-app.lock || goto :fail

echo [3/5] Downloading and verifying the controller driver...
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\get-driver.ps1 || goto :fail

for /f %%V in ('.build-venv\Scripts\python.exe packaging\set_version.py') do set "VERSION=%%V"
if not defined VERSION (echo Couldn't read the version from server.py. & goto :fail)

echo [4/5] Packing PhonePad %VERSION%...
.build-venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --log-level WARN --distpath dist --workpath .build-work packaging\phonepad.spec || goto :fail

echo [5/5] Making the installer...
call :find_iscc
if not defined ISCC (
  echo Inno Setup isn't installed yet. Installing it with winget, Windows' own package manager...
  winget install --id JRSoftware.InnoSetup -e --silent --accept-source-agreements --accept-package-agreements
  call :find_iscc
)
if not defined ISCC (echo Couldn't find Inno Setup. Install it from jrsoftware.org, then run this again. & goto :fail)
"%ISCC%" /Q /DAppVersion=%VERSION% packaging\phonepad.iss || goto :fail

echo.
echo   Done! Your installer is dist\PhonePad-Setup-%VERSION%.exe
echo   Its SHA-256 fingerprint, if you want to check the file later:
certutil -hashfile dist\PhonePad-Setup-%VERSION%.exe SHA256 | findstr /v /c:"hash"
echo.
pause
exit /b 0

:find_iscc
set "ISCC="
for %%P in ("%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe") do if exist %%P set "ISCC=%%~P"
exit /b 0

:fail
echo.
echo   Build stopped. Scroll up to the first error, or send a screenshot to Claude.
pause
exit /b 1

@echo off
cd /d "%~dp0"
echo Checking what PhonePad needs (packages are checked against pinned hashes)...
python -m pip install -q --disable-pip-version-check --require-hashes -r packaging\requirements-run.lock || (echo Install failed. Is Python installed and on PATH? & pause & exit /b 1)
python server.py --mode keyboard
pause

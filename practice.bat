@echo off
setlocal
cd /d "%~dp0"
set "HOST=127.0.0.1"
set "PORT=5387"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  echo Please run start.bat to set up Python first.
  pause
  exit /b 1
)
start "" "http://127.0.0.1:5387/host"
".venv\Scripts\python.exe" app.py
pause

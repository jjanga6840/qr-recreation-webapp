@echo off
rem QR Recreation - Windows one-click launcher
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title QR Recreation Server

if "%PORT%"=="" set "PORT=3000"

where python >nul 2>nul
if errorlevel 1 (
  echo.
  echo [안내] Python 3 가 설치되어 있지 않아요.
  echo        https://www.python.org/downloads/ 에서 설치할 때 "Add python.exe to PATH" 를 꼭 체크하세요!
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] 처음 실행이라 가상환경(.venv)을 만드는 중...
  python -m venv .venv
)
call ".venv\Scripts\activate.bat"

python -c "import flask, flask_socketio, qrcode, simple_websocket" >nul 2>nul
if errorlevel 1 (
  echo [2/3] 필요한 부품을 설치하는 중... ^(인터넷이 필요해요, 처음 한 번만^)
  python -m pip install --upgrade pip >nul 2>nul
  python -m pip install -r requirements.txt
)

echo [3/3] 서버를 켜는 중...
echo.
echo   무대 화면(MC)   :  http://localhost:%PORT%/host
echo   같은 와이파이 폰 :  http://[내 PC IP]:%PORT%/play?room=4829   ^(QR을 찍으면 자동으로 열려요^)
echo.
echo   * 이 검은 창을 닫으면 서버가 꺼져요. 행사가 끝날 때까지 그대로 두세요!
start "" cmd /c "timeout /t 2 /nobreak >nul & start http://localhost:%PORT%/host"

python app.py
echo.
echo 서버가 종료되었습니다.
pause

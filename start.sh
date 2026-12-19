#!/usr/bin/env bash
# 🎮 QR 레크리에이션 — Mac / Linux 원클릭 실행 스크립트
# 사용법:  ./start.sh     (터미널에서 실행)
set -e
cd "$(dirname "$0")"

PORT="${PORT:-3000}"
export PORT
HOST="${HOST:-0.0.0.0}"
export HOST

PY="python3"
command -v python3 >/dev/null 2>&1 || PY="python"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "[안내] Python 3 가 필요합니다. https://www.python.org/downloads/ 에서 설치해 주세요."
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/3] 처음 실행이라 가상환경(.venv)을 만드는 중..."
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
. .venv/bin/activate

if ! python -c "import flask, flask_socketio, qrcode, simple_websocket" >/dev/null 2>&1; then
  echo "[2/3] 필요한 부품을 설치하는 중... (인터넷이 필요해요, 처음 한 번만)"
  python -m pip install --upgrade pip >/dev/null 2>&1 || true
  python -m pip install -r requirements.txt
fi

echo "[3/3] 서버를 켜는 중..."
(
  sleep 2
  URL="http://localhost:${PORT}/host"
  if command -v open >/dev/null 2>&1; then open "$URL" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1 || true
  fi
) >/dev/null 2>&1 &

exec python app.py

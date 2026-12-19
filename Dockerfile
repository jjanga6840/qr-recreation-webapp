# 🎮 QR 레크리에이션 — 클라우드(Render / Railway / Fly.io / Docker) 배포용
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=3000

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Render 무료 티어는 PORT 환경변수를 자동으로 넣어 줍니다 (없으면 3000).
# 주의: 방·점수 상태는 메모리에 있으므로 워커는 반드시 1개(threads 로 동시 접속 처리)여야 합니다.
EXPOSE 3000
CMD ["sh", "-c", "exec gunicorn --worker-class gthread --workers 1 --threads 128 --timeout 120 --bind 0.0.0.0:${PORT:-3000} app:app"]

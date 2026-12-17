FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml ./
COPY app ./app
COPY mcp_server ./mcp_server
COPY migrations ./migrations
COPY alembic.ini ./
COPY sample_data ./sample_data
RUN pip install --no-cache-dir ".[mcp]"
RUN useradd --create-home appuser
USER appuser
EXPOSE 8000
# 데모 모드 시작: 쓰기 가능한 /tmp 에 SQLite 를 샘플로 새로 만들고, 플랫폼이 준 $PORT 로 연다.
# (/app 은 root 소유라 appuser 가 ./local.db 를 만들 수 없음 · railway.json 의 startCommand 와 같은 내용)
CMD ["sh", "-c", "export DATABASE_URL=\"${DATABASE_URL:-sqlite:////tmp/demo.db}\" DEMO_NOW=\"${DEMO_NOW:-2026-12-14T09:00:00}\" && rm -f /tmp/demo.db && python -m app.jobs && exec uvicorn app.api:app --host 0.0.0.0 --port \"${PORT:-8000}\""]

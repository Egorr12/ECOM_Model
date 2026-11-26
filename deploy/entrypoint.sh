#!/bin/sh
set -e
# Миграции применяются автоматически при старте контейнера (ТЗ, «Развёртывание»)
if [ -n "$DATABASE_URL" ]; then
  alembic upgrade head
fi
exec uvicorn app.main:app --host 0.0.0.0 --port "${APP_PORT:-8080}" --proxy-headers

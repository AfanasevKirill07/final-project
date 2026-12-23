#!/bin/sh
# Миграции применяются при старте приложения, затем exec — чтобы сигналы
# (SIGTERM от docker compose down) приходили самому uvicorn, а не shell.
set -e
alembic upgrade head
exec "$@"

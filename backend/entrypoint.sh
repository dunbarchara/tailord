#!/bin/sh
set -e

# Migrations are not run here. The deploy workflow runs `alembic upgrade head` once per
# deploy in a Container Apps job, so replicas starting in parallel never race on the schema.
exec uv run uvicorn app.main:app --host 0.0.0.0 --port 8000

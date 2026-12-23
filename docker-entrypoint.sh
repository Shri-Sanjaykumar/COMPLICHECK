#!/bin/sh
set -eu

echo "[CompliCheck] Bootstrapping database, migrations, and compliance knowledge base..."
python -m app.db_bootstrap --timeout 60

WORKERS="${UVICORN_WORKERS:-1}"
echo "[CompliCheck] Starting FastAPI server on 0.0.0.0:${COMPLICHECK_PORT:-8000} (workers=${WORKERS})..."
exec uvicorn app.api.main:app \
  --host 0.0.0.0 \
  --port "${COMPLICHECK_PORT:-8000}" \
  --workers "${WORKERS}" \
  --proxy-headers \
  --forwarded-allow-ips="*"

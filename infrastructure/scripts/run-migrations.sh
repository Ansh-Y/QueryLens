#!/usr/bin/env bash
set -euo pipefail

# Controlled Alembic migration runner with pre-flight readiness check and failure safety.
# Runs migrations once (never inside multi-replica API processes) with optional pre-migration backup.

BACKEND_DIR="${BACKEND_DIR:-backend}"
PRE_MIGRATION_BACKUP="${PRE_MIGRATION_BACKUP:-false}"
ALLOW_MIGRATION_DOWNGRADE="${ALLOW_MIGRATION_DOWNGRADE:-false}"

echo "[migrate] Checking current revision..."
CURRENT_REV="$(alembic -c "${BACKEND_DIR}/alembic.ini" current || true)"
echo "[migrate] Current DB state: ${CURRENT_REV:-<uninitialized>}"

if [ "$PRE_MIGRATION_BACKUP" = "true" ]; then
    echo "[migrate] Taking pre-migration backup..."
    ./infrastructure/scripts/backup-db.sh
fi

echo "[migrate] Applying alembic upgrade head..."
if ! alembic -c "${BACKEND_DIR}/alembic.ini" upgrade head; then
    echo "[migrate] ERROR: Migration failed! Live data preserved inside transactional DDL where supported." >&2
    echo "[migrate] Inspect error, fix root cause, or restore from latest backup using restore-db.sh." >&2
    exit 1
fi

echo "[migrate] Verifying model-to-schema parity..."
alembic -c "${BACKEND_DIR}/alembic.ini" check
echo "[migrate] OK: Schema matches current heads cleanly."

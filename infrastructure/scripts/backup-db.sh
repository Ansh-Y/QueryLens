#!/usr/bin/env bash
set -euo pipefail

# Automated PostgreSQL custom-format backup with SHA-256 checksum and retention pruning.
# Works either against the local/prod Docker container or directly via PGHOST/PGUSER/PGDATABASE.

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
DB_SERVICE="${DB_SERVICE:-app-postgres}"
DB_USER="${APP_DB_USER:-querylens}"
DB_NAME="${APP_DB_NAME:-querylens_app}"
BACKUP_DIR="${BACKUP_DIR:-./backups/postgres}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
RETENTION_MIN_KEEP="${BACKUP_RETENTION_MIN_KEEP:-7}"
USE_DOCKER="${USE_DOCKER:-true}"

mkdir -p "$BACKUP_DIR"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="${BACKUP_DIR}/${DB_NAME}_${TIMESTAMP}.dump"
CHECKSUM_FILE="${BACKUP_FILE}.sha256"

echo "[backup] Dumping ${DB_NAME} to ${BACKUP_FILE}..."
if [ "$USE_DOCKER" = "true" ]; then
    docker compose -f "$COMPOSE_FILE" exec -T "$DB_SERVICE" \
        pg_dump -U "$DB_USER" -d "$DB_NAME" --format=custom --compress=9 --no-owner --no-acl \
        > "$BACKUP_FILE"
else
    pg_dump -U "$DB_USER" -d "$DB_NAME" --format=custom --compress=9 --no-owner --no-acl \
        > "$BACKUP_FILE"
fi

if [ ! -s "$BACKUP_FILE" ]; then
    echo "[backup] ERROR: Backup file is empty: ${BACKUP_FILE}" >&2
    rm -f "$BACKUP_FILE"
    exit 1
fi

if command -v sha256sum >/dev/null 2>&1; then
    (cd "$(dirname "$BACKUP_FILE")" && sha256sum "$(basename "$BACKUP_FILE")" > "$(basename "$CHECKSUM_FILE")")
else
    (cd "$(dirname "$BACKUP_FILE")" && shasum -a 256 "$(basename "$BACKUP_FILE")" > "$(basename "$CHECKSUM_FILE")")
fi

# Retention pruning: keep at least RETENTION_MIN_KEEP newest dumps, prune older than RETENTION_DAYS
TOTAL_DUMPS="$(ls -1t "${BACKUP_DIR}/${DB_NAME}_"*.dump 2>/dev/null | wc -l | tr -d ' ')"
if [ "$TOTAL_DUMPS" -gt "$RETENTION_MIN_KEEP" ]; then
    EXCEEDED=$((TOTAL_DUMPS - RETENTION_MIN_KEEP))
    # Delete files both older than RETENTION_DAYS and outside the minimum kept window
    ls -1t "${BACKUP_DIR}/${DB_NAME}_"*.dump | tail -n "$EXCEEDED" | while IFS= read -r OLD_FILE; do
        if find "$OLD_FILE" -mtime +"$RETENTION_DAYS" | grep -q .; then
            echo "[backup] Pruning expired backup: ${OLD_FILE}"
            rm -f "$OLD_FILE" "${OLD_FILE}.sha256"
        fi
    done
fi

echo "[backup] OK: ${BACKUP_FILE} (checksum: ${CHECKSUM_FILE})"

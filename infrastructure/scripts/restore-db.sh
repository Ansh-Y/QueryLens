#!/usr/bin/env bash
set -euo pipefail

# Verify checksum and restore a PostgreSQL custom-format dump into a target database.
# Usage: restore-db.sh --file path/to/dump.dump --target-db querylens_restore_test [--confirm-restore]

BACKUP_FILE=""
TARGET_DB="${TARGET_DB:-}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
DB_SERVICE="${DB_SERVICE:-app-postgres}"
DB_USER="${APP_DB_USER:-querylens}"
RUNTIME_ROLE="${APP_RUNTIME_DB_USER:-querylens_runtime}"
USE_DOCKER="${USE_DOCKER:-true}"
CONFIRMED="false"

while [ "$#" -gt 0 ]; do
    case "$1" in
        --file)
            BACKUP_FILE="$2"
            shift 2
            ;;
        --target-db)
            TARGET_DB="$2"
            shift 2
            ;;
        --confirm-restore)
            CONFIRMED="true"
            shift
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 2
            ;;
    esac
done

if [ -z "$BACKUP_FILE" ] || [ -z "$TARGET_DB" ]; then
    echo "Usage: $0 --file <backup.dump> --target-db <db_name> --confirm-restore" >&2
    exit 2
fi

if [ "$CONFIRMED" != "true" ]; then
    echo "[restore] Aborted: pass --confirm-restore to authorize database write into '${TARGET_DB}'." >&2
    exit 1
fi

if [ ! -f "$BACKUP_FILE" ]; then
    echo "[restore] ERROR: Backup file not found: $BACKUP_FILE" >&2
    exit 1
fi

CHECKSUM_FILE="${BACKUP_FILE}.sha256"
if [ -f "$CHECKSUM_FILE" ]; then
    echo "[restore] Verifying SHA-256 checksum..."
    if command -v sha256sum >/dev/null 2>&1; then
        (cd "$(dirname "$BACKUP_FILE")" && sha256sum -c "$(basename "$CHECKSUM_FILE")")
    else
        (cd "$(dirname "$BACKUP_FILE")" && shasum -a 256 -c "$(basename "$CHECKSUM_FILE")")
    fi
fi

run_psql() {
    local db="$1"
    local sql="$2"
    if [ "$USE_DOCKER" = "true" ]; then
        docker compose -f "$COMPOSE_FILE" exec -T "$DB_SERVICE" \
            psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$db" -c "$sql"
    else
        psql -v ON_ERROR_STOP=1 -U "$DB_USER" -d "$db" -c "$sql"
    fi
}

echo "[restore] Ensuring target database '${TARGET_DB}' exists..."
if [ "$USE_DOCKER" = "true" ]; then
    EXISTS="$(docker compose -f "$COMPOSE_FILE" exec -T "$DB_SERVICE" psql -At -U "$DB_USER" -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '${TARGET_DB}'")"
else
    EXISTS="$(psql -At -U "$DB_USER" -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '${TARGET_DB}'")"
fi

if [ "$EXISTS" != "1" ]; then
    run_psql postgres "CREATE DATABASE \"${TARGET_DB}\" OWNER \"${DB_USER}\";"
fi

run_psql "$TARGET_DB" "CREATE EXTENSION IF NOT EXISTS pgcrypto;"

echo "[restore] Restoring archive into '${TARGET_DB}'..."
if [ "$USE_DOCKER" = "true" ]; then
    cat "$BACKUP_FILE" | docker compose -f "$COMPOSE_FILE" exec -T "$DB_SERVICE" \
        pg_restore -U "$DB_USER" -d "$TARGET_DB" --clean --if-exists --no-owner --no-acl --exit-on-error
else
    pg_restore -U "$DB_USER" -d "$TARGET_DB" --clean --if-exists --no-owner --no-acl --exit-on-error "$BACKUP_FILE"
fi

echo "[restore] Re-applying runtime role grants on '${TARGET_DB}' if role exists..."
run_psql "$TARGET_DB" "
DO \$\$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${RUNTIME_ROLE}') THEN
        EXECUTE format('GRANT USAGE ON SCHEMA public TO %I', '${RUNTIME_ROLE}');
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO %I', '${RUNTIME_ROLE}');
        EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I', '${RUNTIME_ROLE}');
    END IF;
END \$\$;
"

echo "[restore] OK: Restore completed into '${TARGET_DB}'."

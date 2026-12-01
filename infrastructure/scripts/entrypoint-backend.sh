#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
    echo "Running Alembic database migrations..."
    alembic -c /app/backend/alembic.ini upgrade head
fi

exec "$@"

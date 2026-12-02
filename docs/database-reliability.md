# QueryLens Database Reliability, Backup & Recovery Runbook

This document defines backup retention, disaster recovery testing, migration safety, connection pooling, and readiness verification for QueryLens PostgreSQL databases (`querylens_app` control plane and `querylens_demo` controlled data plane).

---

## 1. Automated Backup Procedure & Retention Policy

- **Script**: `infrastructure/scripts/backup-db.sh`
- **Format**: PostgreSQL custom compressed archive (`pg_dump --format=custom --compress=9 --no-owner --no-acl`), paired with a `.sha256` integrity digest.
- **Default Retention Policy**:
  - `BACKUP_RETENTION_DAYS=14` (prune backups older than 14 days).
  - `BACKUP_RETENTION_MIN_KEEP=7` (never prune below the 7 most recent backups regardless of age).
- **Recommended Production Schedule**:
  - **Managed Postgres (Neon / Render)**: Enable provider automated daily snapshots / PITR, plus nightly offsite `pg_dump` export to S3/R2 or encrypted host disk via cron (`0 2 * * *`).
  - **Self-Hosted Docker (`docker-compose.prod.yml`)**: Run `./infrastructure/scripts/backup-db.sh` on the host before deployments (`PRE_MIGRATION_BACKUP=true`) and via daily cron/systemd timer.

---

## 2. Database Restore Procedure

- **Script**: `infrastructure/scripts/restore-db.sh`
- **Safety Invariants**:
  1. Verifies `.sha256` digest before touching PostgreSQL.
  2. Requires explicit `--confirm-restore` flag to prevent accidental overwrites.
  3. Enables `pgcrypto`, restores with `--clean --if-exists --no-owner --no-acl --exit-on-error`, and re-applies `SELECT, INSERT, UPDATE, DELETE` grants for `querylens_runtime` so RLS continues operating seamlessly.
- **Restore Command (Isolated Verification First)**:
  ```bash
  ./infrastructure/scripts/restore-db.sh \
    --file ./backups/postgres/querylens_app_20261202T100000Z.dump \
    --target-db querylens_restore_verify \
    --confirm-restore
  ```

---

## 3. Alembic Migration Strategy & Failure Handling

- **Dedicated Migrator Execution**: In `docker-compose.prod.yml` and `infrastructure/deploy/render.yaml`, Alembic executes ONCE as an isolated pre-deploy step (`migrator` service / `preDeployCommand`), never inside horizontal API replicas.
- **Role Separation**: Migrations connect via `APP_DATABASE_URL` (`querylens` owner), whereas runtime API + Celery traffic uses `APP_RUNTIME_DATABASE_URL` (`querylens_runtime` `NOSUPERUSER`), preserving PostgreSQL RLS enforcement.
- **Failure Handling**:
  - All migrations run inside single-transaction blocks in `alembic/env.py` (`with context.begin_transaction()`). PostgreSQL transactional DDL automatically rolls back partial schema edits if an `upgrade()` statement fails.
  - `infrastructure/scripts/run-migrations.sh` optionally invokes `backup-db.sh` (`PRE_MIGRATION_BACKUP=true`) prior to applying DDL and runs `alembic check` afterward to prove schema/model parity.
  - Destructive migrations (`DROP COLUMN`, `DROP TABLE`, downgrade in production) require explicit approval and a verified pre-migration snapshot.

---

## 4. Connection Pooling & Database Readiness

- **Configured in `backend/app/core/config.py` & `database.py`**:
  - `DB_POOL_SIZE` (default `10`), `DB_MAX_OVERFLOW` (default `20`) for async API engine; capped worker sync engine pool (`min(db_pool_size, 10)`).
  - `pool_pre_ping=True`, `DB_POOL_RECYCLE=1800` (prevents stale TCP connections through cloud proxies), `DB_POOL_TIMEOUT=30`.
  - Optional TLS enforcement via `APP_DB_SSLMODE=require` and `DEMO_DB_SSLMODE=require`.
- **Readiness Endpoint (`GET /api/v1/health/ready`)**:
  - Concurrently verifies `SELECT 1` on both `app-postgres` and `demo-postgres` plus `PING` on Redis, returning `200 ready` or `503 degraded` with per-dependency latencies.

# QueryLens Deployment Guide

QueryLens supports **two complete production deployment paths**:
1. **Local / Single-VPS Self-Hosted Production Stack** (`docker-compose.prod.yml`) — recommended for single-node `$4–$6/month` deployments and full local production testing.
2. **Cloud PaaS Architecture** (`Vercel` Frontend + `Render` Blueprint for API/Worker/Postgres/Redis, or `Neon` + `Upstash`) — cost-conscious cloud path documented in [Cloud Architecture Comparison](cloud-architecture-comparison.md).

> **Approval Policy**: No cloud infrastructure or remote deployment is automated without explicit approval. Configure secrets outside Git and use protected GitHub Environments (`production`) before triggering remote deploy workflows.

---

## Option A: Self-Hosted Production Docker Compose (`docker-compose.prod.yml`)

### Topology Summary
- `app-postgres`: PostgreSQL 16 control plane (internal `backend_net` only, persistent volume `app_pg_prod_data`).
- `demo-postgres`: PostgreSQL 16 controlled demo dataset (internal `backend_net` only, persistent volume `demo_pg_prod_data`).
- `redis`: Authenticated Redis 7 (`--requirepass`, `--appendonly yes`, `--maxmemory 256mb`, `--maxmemory-policy volatile-lru`).
- `migrator`: One-shot Alembic container (`alembic upgrade head`) running as table owner `querylens` before API/worker startup.
- `backend`: Multi-worker Uvicorn container running as non-root `appuser` (`uid 10001`), connecting to Postgres as restricted role `querylens_runtime`.
- `worker`: Dedicated Celery worker container (`concurrency=2`, `stop_grace_period: 75s`).
- `frontend`: Minimal `nginx:1.27-alpine` static SPA container (`77.5 MB`) with gzip, SPA fallback, security headers, `.map` blocking, and `/api/` reverse proxy.

### Deployment Steps
1. Prepare production environment secrets:
   ```bash
   cp .env.production.example .env.production
   ```
2. Generate strong secrets (never commit `.env.production`):
   ```bash
   python3 -c "from cryptography.fernet import Fernet; print('CREDENTIAL_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
   python3 -c "import secrets; print('JWT_SECRET_KEY=' + secrets.token_urlsafe(48))"
   ```
3. Set `APP_ENV=production`, `COOKIE_SECURE=true`, HTTPS `CORS_ORIGINS`, strong DB/Redis passwords, and `METRICS_BEARER_TOKEN`.
   *(For local HTTP-only verification without TLS, set `APP_ENV=staging` and `COOKIE_SECURE=false`.)*
4. Place a TLS reverse proxy (e.g., Caddy or Cloudflare Tunnel) in front of port `8088` (or `443`).
5. Validate, build, and start cleanly:
   ```bash
   ENV_FILE=.env.production docker compose --env-file .env.production -f docker-compose.prod.yml config -q
   ENV_FILE=.env.production docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build --wait
   ```
6. Verify readiness:
   ```bash
   curl -sf https://your-domain.example.com/api/v1/health/ready
   ```

---

## Option B: Cost-Conscious Cloud PaaS (`Vercel` + `Render` / `Neon`)

### 1. Database & Roles Setup
Provision PostgreSQL 16 instances (Neon Free/Launch or Render Postgres) and run role bootstrap (`init-app-db.sh` & `init-demo-db.sh` equivalents) so `querylens_runtime` (`NOSUPERUSER`, `NOINHERIT`) handles runtime queries and `querylens_readonly` handles demo target `EXPLAIN`.

### 2. Backend + Worker Blueprint (`infrastructure/deploy/render.yaml`)
1. Connect GitHub repository in Render -> **Blueprints** -> select `infrastructure/deploy/render.yaml`.
2. Fill manual `sync: false` secrets in Render Dashboard:
   - `APP_RUNTIME_DATABASE_URL` (`postgresql://querylens_runtime:...`)
   - `DEMO_DATABASE_URL` (`postgresql://querylens_readonly:...`)
   - `DEMO_DB_READONLY_PASSWORD`
   - `CREDENTIAL_ENCRYPTION_KEY` (generated Fernet key)
   - `CORS_ORIGINS` (e.g. `https://app.yourdomain.com`)
   - `ALLOWED_TARGET_HOSTS` (your demo Postgres hostname)
3. Note QueryLens automatically normalizes `postgres://` / `postgresql://` PaaS connection strings to `postgresql+psycopg://` (`config.py`).

### 3. Frontend Deployment (`frontend/vercel.json`)
1. Import repository in Vercel with **Root Directory = `frontend`**.
2. Set `VITE_API_BASE_URL=https://api.yourdomain.com/api/v1` (or Render URL).
3. **Cookie/Domain Guidance**:
   - **Recommended**: Put frontend on `app.yourdomain.com` and API on `api.yourdomain.com` (`COOKIE_SAMESITE=lax`, `COOKIE_SECURE=true`).
   - **Cross-site fallback** (`*.vercel.app` -> `*.onrender.com`): Set `COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`, and exact `CORS_ORIGINS=https://your-app.vercel.app`.

---

## Backups, Migrations & Rollback Checklists

See [Database Reliability Runbook](database-reliability.md) for:
- `infrastructure/scripts/backup-db.sh` (custom gzipped dumps + SHA-256 + 14-day / min-7 retention).
- `infrastructure/scripts/restore-db.sh` (`--confirm-restore` safety gate + isolated test verification).
- `infrastructure/scripts/run-migrations.sh` (pre-migration backup + transactional Alembic DDL + `alembic check`).
- GitHub Actions gated deploys via [deploy-production.yml](../.github/workflows/deploy-production.yml) requiring manual approval in the protected `production` GitHub Environment.

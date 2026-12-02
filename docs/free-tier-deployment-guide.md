# QueryLens $0/Month Free-Tier Deployment Guide

> **Approval & Zero-Cost Policy**: No cloud resources have been created or deployed. Follow this guide only after explicitly reviewing the [Free-Tier Limitations](free-tier-limitations.md) and confirming every item in the **Zero-Billing Cost Safety Checklist** below.

---

## Free Stack Topology

| Layer | Free Service | Blueprint / Setup Artifact |
|---|---|---|
| **Frontend** | Render Static Site (`plan: free`) | `infrastructure/deploy/render.free.yaml` (`querylens-web`) |
| **Backend API** | Render Free Web Service (`free_demo` mode, `UVICORN_WORKERS=1`) | `infrastructure/deploy/render.free.yaml` (`querylens-api`) |
| **Control Plane DB** | Neon Free Project #1 (`querylens_app`, 1 GB max) | `database/setup/neon_init_app.sql` + `RUN_MIGRATIONS=true` / `alembic upgrade head` |
| **Demo Target DB** | Neon Free Project #2 (`querylens_demo`, `80 MB` dataset) | `database/schema/01_init_demo.sql` + `02_seed_benchmark.sql` + `database/setup/neon_init_demo.sql` |
| **Redis (Optional)** | None (`REDIS_ENABLED=false` default) or Upstash Free (`rediss://`) | L1 LRU + in-memory rate limit default; enable `REDIS_ENABLED=true` when attaching Upstash |

---

## Stage 6 — Zero-Billing Cost Safety Checklist (Mandatory Before Provisioning)

Confirm every item manually before clicking Deploy:
- [ ] **Blueprint Selection**: Deploy **`infrastructure/deploy/render.free.yaml`** (NEVER `infrastructure/deploy/render.yaml`, which specifies a paid `starter` background worker).
- [ ] **Render Static Site**: Confirmed **`runtime: static`** (`$0/month` CDN tier).
- [ ] **Render Web Service**: Confirmed **Plan = `Free ($0/month)`** (`512 MB RAM`). Disable any auto-scale or paid instance upgrade options.
- [ ] **No Paid Background Worker**: Confirmed `CELERY_ENABLED=false`, `QUERY_EXECUTION_MODE=free_demo`, zero `type: worker` services configured.
- [ ] **No Persistent Disk**: Confirmed zero paid Render Disk attachments (`app_pg_data` lives in Neon Free, not on container ephemeral disk).
- [ ] **No Render Managed DB / Key Value**: Confirmed zero Render Postgres/Redis resources provisioned (avoids 30-day Render DB expiration and paid upgrades).
- [ ] **Neon Free Tier**: Two Neon Free projects confirmed on **Free Plan** with billing alerts / zero-overage free limits enabled.
- [ ] **Upstash Free Tier (if enabled)**: Database confirmed on **Free Plan** (`500k` commands/mo cap, **Auto-Upgrade disabled**).
- [ ] **No Payment Method Stored / No Unexpected Billing**: Verified no credit-card auto-upgrade triggers are active on any free account.

---

## Step 1 — Provision & Initialize Dual Neon Free PostgreSQL Projects

### 1A. Application Database (`querylens_app`)
1. Create Neon Project #1 on the **Free** plan (database name: `querylens_app`, owner role e.g. `neondb_owner` or `querylens`).
2. Save the **Direct Admin URL** (`NEON_APP_ADMIN_URL`, non-pooler endpoint recommended for DDL/role creation).
3. Generate a strong runtime password and initialize the non-superuser RLS role (`querylens_runtime`):
   ```bash
   psql "$NEON_APP_ADMIN_URL" \
     -v runtime_password='REPLACE_WITH_GENERATED_RUNTIME_PASSWORD' \
     -f database/setup/neon_init_app.sql
   ```
4. Apply Alembic migrations cleanly from local workstation before deploy (note: Render's `plan: free` does not support `preDeployCommand`, so `render.free.yaml` runs idempotent boot migrations via `RUN_MIGRATIONS=true` in `entrypoint-backend.sh` as well):
   ```bash
   APP_DATABASE_URL="$NEON_APP_ADMIN_URL" .venv/bin/alembic -c backend/alembic.ini upgrade head
   APP_DATABASE_URL="$NEON_APP_ADMIN_URL" .venv/bin/alembic -c backend/alembic.ini check
   ```
5. Construct `APP_RUNTIME_DATABASE_URL` replacing username & password with `querylens_runtime` + your generated password (keeping `?sslmode=require`).

### 1B. Controlled Demo Target Database (`querylens_demo`)
1. Create a **separate** Neon Project #2 on the **Free** plan (database name: `querylens_demo`) so target SQL queries never share locks or CPU budgets with control-plane auth tables.
2. Create schema and seed tables (`02_seed_benchmark.sql` takes `~80 MB` out of Neon's `1 GB` quota; alternatively use `01_seed_smoke.sql` for `< 8 MB` minimal seed):
   ```bash
   psql "$NEON_DEMO_ADMIN_URL" -v ON_ERROR_STOP=1 -f database/schema/01_init_demo.sql
   psql "$NEON_DEMO_ADMIN_URL" -v ON_ERROR_STOP=1 -f database/seeds/02_seed_benchmark.sql
   ```
3. Initialize the isolated read-only role `querylens_readonly`:
   ```bash
   psql "$NEON_DEMO_ADMIN_URL" \
     -v readonly_password='REPLACE_WITH_GENERATED_READONLY_PASSWORD' \
     -f database/setup/neon_init_demo.sql
   ```
4. Construct `DEMO_DATABASE_URL` using `querylens_readonly:<password>@<ep-demo-host>/querylens_demo?sslmode=require` and record `<ep-demo-host>` for `ALLOWED_TARGET_HOSTS`.

---

## Step 2 — Configure Upstash Free Redis (Optional)

- **Option 1 (Zero External Redis — Maximum `$0` Simplicity, Default)**:
  1. Keep `REDIS_ENABLED=false` (default in `render.free.yaml`), leave `REDIS_URL` unset, keep `RATE_LIMIT_IN_MEMORY_FALLBACK=true`. Caching stays active via per-process L1 `LRUCache` and rate limiting uses bounded single-node LRU-evicted sliding windows.
- **Option 2 (Upstash Free TLS)**:
  1. Create a **Free** Redis database in the same region as your Render service (e.g., US-East / Oregon / Frankfurt) with Auto-Upgrade disabled.
  2. Copy its **`rediss://default:<password>@<host>:6379`** URI into Render's `REDIS_URL`, set **`REDIS_ENABLED=true`**, and keep `CELERY_ENABLED=false`.

---

## Step 3 — Deploy Backend & Frontend via Render Free Blueprint

1. **Pre-Flight Local Build Check**: Confirm local QA passes (`make lint`, `make test`, `cd frontend && npm run build`).
2. When approved, push your repository to GitHub (`git push origin main`).
3. In Render Dashboard -> **New** -> **Blueprint** -> select your GitHub repository and **explicitly specify Blueprint path**: `infrastructure/deploy/render.free.yaml`.
4. Populate all `sync: false` secrets listed in [Free-Tier Environment Variables](free-tier-environment-variables.md) inside Render, then choose **one** of these cookie architectures:
   - **Recommended for Safari / iOS / Strict Tracking Protection (Same-Origin Rewrite Proxy — `$0`, no domain purchase needed)**:
     1. After `querylens-api` gets its assigned URL (`https://<api-service>.onrender.com`), open `querylens-web` -> **Redirects/Rewrites** in Render Dashboard and add a **Rewrite** rule **above** `/* -> /index.html`:
        - Source: `/api/*`
        - Destination: `https://<api-service>.onrender.com/api/*`
        - Action: **Rewrite**
     2. Set `querylens-web` `VITE_API_BASE_URL=/api/v1` and trigger a manual static build.
     3. Set `querylens-api` `CORS_ORIGINS=https://<web-service>.onrender.com` and `COOKIE_SAMESITE=lax` (`COOKIE_SECURE=true`). Because requests stay first-party to `<web-service>.onrender.com`, Safari ITP preserves refresh cookies across reloads.
   - **Direct Cross-Origin (`*.onrender.com`) Fallback**:
     1. Set `querylens-api` `CORS_ORIGINS=https://<web-service>.onrender.com` and keep `COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`.
     2. Set `querylens-web` `VITE_API_BASE_URL=https://<api-service>.onrender.com/api/v1` and trigger a manual static build.
     3. Note: Chrome/Edge/Firefox (standard) work cleanly; **Safari ITP / iOS WebKit and strict 3rd-party cookie blockers drop `*.onrender.com` cross-site refresh cookies on tab reload**. (Sibling custom subdomains like `app.<your-domain>` + `api.<your-domain>` also avoid PSL 3rd-party blocking if you already own a domain.)

---

## Step 4 — Post-Deploy Cloud Verification Checklist *(Pending Cloud Execution)*

Once live on Render + Neon:
1. **Liveness & Cold Wake**:
   ```bash
   curl -sf https://<api-service>.onrender.com/health
   ```
2. **Readiness (Neon App DB + Neon Demo DB + Upstash/Disabled Redis)**:
   ```bash
   curl -sf https://<api-service>.onrender.com/api/v1/health/ready
   ```
3. **Worker Mode Check (Must Report `disabled` in Free Demo)**:
   ```bash
   curl -sf https://<api-service>.onrender.com/api/v1/health/worker
   ```
4. **Protected Prometheus Metrics**:
   ```bash
   curl -sf -H "Authorization: Bearer $METRICS_BEARER_TOKEN" https://<api-service>.onrender.com/metrics
   ```
5. **Browser End-to-End Flow**:
   - Open `https://<web-service>.onrender.com` -> Click **Explore Guided Demo Workspace** -> Reload browser tab (confirms cross-origin `SameSite=None; Secure` `ql_refresh_token` persistence + CSRF protection) -> Run SQL Validate -> Run Analyze (`free_demo` inline `EXPLAIN`) -> Inspect React Flow Tree & `R1`–`R10` Recommendations -> Compare Benchmarks.

---

## Step 5 — Rollback, Cleanup & Teardown Instructions

- **Rollback Application Release**: In Render Dashboard -> `querylens-api` -> **Events** -> click **Rollback to this deploy** (note Alembic migrations run additively via transactional DDL; restore Neon PITR/branch or `restore-db.sh` snapshot before reverting schema changes).
- **Zero-Cost Full Cleanup**:
  1. Delete `querylens-web` and `querylens-api` services in Render Dashboard -> Settings -> Delete Service.
  2. Delete `querylens_app` and `querylens_demo` projects in Neon Console -> Settings -> Delete Project.
  3. Delete Redis database in Upstash Console (if created).

# QueryLens Production Readiness Audit (Stage 1)

> **Audit Scope**: Complete inspection of Phase 0–5 repository state at commit `bbbe3f02ce9249c940f9bbbc7f544fbb370295d3` covering Dockerfiles, Docker Compose, Nginx, backend/frontend configuration, PostgreSQL migrations & RLS, Redis, Celery workers, JWT/refresh tokens, CORS & trusted proxies, rate limiting, logging, health checks, and CI workflows.

---

## Executive Summary

QueryLens already has strong core application security primitives from Phases 1–5: non-superuser runtime DB access (`querylens_runtime`) with transaction-local PostgreSQL RLS (`SET LOCAL app.current_workspace_id`), read-only target query analysis (`querylens_readonly`), AST-only SQL validation (`pglast`), Argon2id + PyJWT + rotating refresh tokens with reuse family revocation, atomic Redis Lua rate limiting, and structured JSON log redaction.

However, the **packaging, infrastructure, operational reliability, observability, and deployment pipelines** still reflect local development defaults and contain **8 critical/high findings** and **6 medium findings** that must be resolved before production deployment.

---

## Component-by-Component Audit Matrix

| Area | Inspected Files | Current State (Strengths) | Gaps / Risks Identified |
|---|---|---|---|
| **Backend Dockerfile** | `infrastructure/docker/backend.Dockerfile` | Non-root `appuser`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1` | Single-stage image keeps `build-essential` compiler toolchain in runtime; no `HEALTHCHECK`; editable `-e /app/analyzer` install |
| **Frontend Dockerfile & Nginx** | `infrastructure/docker/frontend.Dockerfile`, `infrastructure/nginx/nginx.conf` | Multi-stage `builder` -> `nginx:1.27-alpine` | **Critical**: `prod` stage copies dev `nginx.conf` which proxies `/` to `http://frontend:5173/` (Vite dev server) instead of serving `/usr/share/nginx/html` static assets; no SPA `try_files`, gzip, security headers, or asset cache policy |
| **Docker Compose** | `docker-compose.yml`, `.dockerignore` | Healthchecks defined for Postgres, Redis, backend, worker | Dev bind mounts (`./backend`, `./analyzer`, `./frontend`); DB/Redis ports bound to host `0.0.0.0`; `RUN_MIGRATIONS="true"` inside API container; no CPU/memory limits; no `stop_grace_period`; `.dockerignore` misses `.coverage` & Playwright reports |
| **Backend Config & Startup** | `backend/app/core/config.py`, `backend/app/main.py`, `.env.example` | Typed Pydantic `Settings`; CORS method/header allowlists; `RequestSizeLimitMiddleware` + security headers | No startup fail-fast validation when `APP_ENV=production` (e.g., `COOKIE_SECURE=false`, placeholder `JWT_SECRET_KEY`/`CREDENTIAL_ENCRYPTION_KEY`, permissive `CORS_ORIGINS`); `/docs`, `/redoc`, `/openapi.json` always enabled |
| **Frontend Config** | `frontend/vite.config.ts`, `frontend/index.html`, `frontend/src/main.tsx` | Route & vendor chunk splitting (`vite@8.4.0`), in-memory access JWT, `tsc -b` strictness | `build.sourcemap` not explicitly locked to `false`; no top-level React `ErrorBoundary` or error-tracking hook |
| **PostgreSQL & Migrations** | `backend/alembic/env.py`, `0001_initial_schema.py`, `0002_phase5_refresh_tokens_and_rls.py`, `database.py`, `init-app-db.sh` | Owner role (`querylens`) vs `NOSUPERUSER` `querylens_runtime`; transaction-local RLS GUC hook (`after_begin`) | Hardcoded `pool_size`/`max_overflow` (not env-configurable); missing `pool_recycle`/`pool_timeout`; migrations coupled into API startup instead of dedicated migration step/job; no automated `pg_dump` backup or verified restore runbook |
| **Redis** | `docker-compose.yml`, `backend/app/core/redis_client.py` | Healthy AOF local instance; Lua sliding-window rate limiter; L2 cache fail-soft behavior | No password (`--requirepass`); no `--maxmemory` or `--maxmemory-policy` configured; client helper omits socket timeouts |
| **Celery Worker** | `backend/app/workers/celery_app.py`, `backend/app/workers/tasks.py` | `task_acks_late=True`, `worker_prefetch_multiplier=1`, `task_soft_time_limit=45`, `task_time_limit=60`, `workspace_id` RLS binding | Missing `worker_cancel_long_running_tasks_on_connection_loss`, `result_expires`, broker visibility timeout, worker metrics, and Compose `stop_grace_period >= 70s` |
| **Monitoring & Health** | `backend/app/api/v1/health.py`, `health_service.py`, `logging.py`, `middleware/request_id.py` | `/health`, `/health/ready`, `/health/cache`, `X-Request-ID`, redacted `JsonLogFormatter` | No HTTP request latency/error-rate metrics, no DB pool metrics, no Celery task success/failure/duration metrics, no protected `/metrics` endpoint |
| **CI/CD Workflows** | `.github/workflows/*.yml` | 6 baseline workflows (lint, unit, frontend build, integration, docker, security audit) | `integration-tests.yml` lacks `querylens_runtime`/`JWT_SECRET_KEY`/Phase 4–5 integration coverage; no Playwright E2E workflow; missing explicit least-privilege `permissions`; no protected `production` deploy gate |
| **Demo & Portfolio UX** | `database/seeds/`, `frontend/src/pages/` | Synthetic 500k+ row `querylens_demo` dataset + starter connection per new account | No pre-seeded demo workspace with rich saved queries/plans/recommendations/benchmarks or interactive 6-step onboarding flow |

---

## Detailed Findings & Remediation Plan

### Critical & High Severity Findings

1. **[CRIT-01] Broken Production Frontend Image (`nginx.conf` Mismatch)**
   - **Evidence**: `frontend.Dockerfile` lines 15–19 copy `dist/` to `/usr/share/nginx/html` and overwrite `/etc/nginx/conf.d/default.conf` with `infrastructure/nginx/nginx.conf`, whose `location /` proxies to `http://frontend:5173/`.
   - **Impact**: A standalone production `querylens-frontend` container fails (`502 Bad Gateway` because `frontend:5173` does not exist) and cannot serve SPA static bundles.
   - **Fix (Stage 2)**: Keep `infrastructure/nginx/nginx.conf` for dev proxy profile if needed, add a dedicated `infrastructure/nginx/nginx.prod.conf` serving `/usr/share/nginx/html` with `try_files $uri $uri/ /index.html`, gzip compression, immutable cache headers for hashed `/assets/*`, `no-cache` for `index.html`, security headers, `/api/` + `/health` upstream proxy (or configurable API proxy), and explicit `server_tokens off;`.

2. **[CRIT-02] No Separate Production Docker Compose Topology**
   - **Evidence**: `docker-compose.yml` mounts writable local directories, exposes DB/Redis ports (`5432`, `5433`, `6379`) to the host, runs Vite dev server (`target: dev`), and starts API with `RUN_MIGRATIONS=true`.
   - **Impact**: Code drift, exposed internal data stores, race conditions across multi-replica migrations, and unsafe ungraceful stops (`SIGTERM` kills Celery mid-task after 10s Docker default while `task_time_limit=60s`).
   - **Fix (Stage 2)**: Create `docker-compose.prod.yml` with isolated internal networks, non-exposed Postgres/Redis ports, dedicated `migrator` one-shot service (`alembic upgrade head`), multi-worker `uvicorn` API, separate graceful Celery worker (`stop_grace_period: 75s`), `prod` Nginx frontend container, container `mem_limit`/`cpus` resource budgets, and `no-new-privileges` hardening—while keeping `docker-compose.yml` intact for local development.

3. **[CRIT-03] Unauthenticated & Unbounded Redis**
   - **Evidence**: `docker-compose.yml` lines 44–56 start `redis-server --appendonly yes` with zero authentication (`--requirepass`) and no `maxmemory` / eviction cap.
   - **Impact**: Risk of OOM crashes under high workload or cache saturation, plus unauthenticated access on shared bridges.
   - **Fix (Stage 2)**: Require `REDIS_PASSWORD` in production Compose (`--requirepass`, `--maxmemory 256mb`, `--maxmemory-policy volatile-lru`, `--appendonly yes`), document Redis AOF vs RDB persistence trade-offs, and add socket timeouts in `redis_client.py`.

4. **[CRIT-04] Missing Production Startup Guardrails & Unprotected Env Validation**
   - **Evidence**: `config.py` defaults (`cookie_secure=False`, `cors_origins="http://localhost:5173,http://localhost:8080"`, empty `jwt_secret_key`/`credential_encryption_key`) allow the app to boot until first runtime failure; OpenAPI `/docs` and `/redoc` stay open regardless of `APP_ENV`.
   - **Impact**: Deploying with accidental dev flags could allow non-HTTPS refresh cookies (`Secure` missing), weak/placeholder keys at boot, or unwanted localhost CORS origins.
   - **Fix (Stage 2 & Stage 3)**: Add `validate_production_settings()` invoked in `create_app()`/`lifespan` when `APP_ENV=production` (verifying non-placeholder `JWT_SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY`, `uses_restricted_runtime_role`, `COOKIE_SECURE=true`, HTTPS non-localhost `CORS_ORIGINS`), disable `/docs` & `/redoc` when `EXPOSE_API_DOCS=false` in production, and document `.env.production.example`.

5. **[CRIT-05] Missing Automated Database Backup, Retention & Tested Restore Workflow**
   - **Evidence**: `infrastructure/scripts/` contains only `init-*.sh`, `entrypoint-backend.sh`, and micro-benchmark scripts.
   - **Impact**: Zero automated disaster recovery or backup verification if DB corruption or accidental deletion occurs.
   - **Fix (Stage 4)**: Implement `infrastructure/scripts/backup-db.sh` (`pg_dump --format=custom`, SHA-256 checksum, configurable retention pruning), `restore-db.sh` (non-destructive safety confirmation & target DB verification), `run-migrations.sh` (lock-safe retry & pre-backup hook option), and test backup + clean restore locally against live Docker Postgres.

6. **[CRIT-06] Stale CI Integration Workflow & Missing E2E / Approval Deploy Workflows**
   - **Evidence**: `.github/workflows/integration-tests.yml` skips creating `querylens_runtime` and `querylens_readonly`, omits `JWT_SECRET_KEY`, and only runs `test_vertical_slice_e2e.py`. No Playwright E2E workflow or guarded deployment workflow exists.
   - **Impact**: Phase 4 & 5 integration tests (`test_rls_enforcement.py`, `test_security_live.py`, `test_phase4_e2e.py`) and browser E2E regressions would fail or go undetected on PRs.
   - **Fix (Stage 5)**: Update all existing workflows (`permissions`, dependency caching, `pip-audit`, coverage/test reports, image metadata tagging, Phase 5 DB init/env in integration tests) and add `.github/workflows/playwright-e2e.yml` plus `.github/workflows/deploy-production.yml` gated on GitHub `environment: production` manual approval.

7. **[CRIT-07] Missing Request, DB Pool, Worker Metrics & Frontend Error Boundary**
   - **Evidence**: Only `/health/cache` exposes metrics; FastAPI requests, SQLAlchemy pool usage, and Celery task failures have zero in-process metrics; React root has no `ErrorBoundary`.
   - **Impact**: Operators cannot track API p95 latency, 5xx rates, worker queue failures, or unhandled frontend runtime errors.
   - **Fix (Stage 6)**: Implement an in-process thread-safe Prometheus/JSON telemetry registry (`metrics_service.py`), HTTP request timing middleware, SQLAlchemy pool checkout counters, Celery `task_prerun`/`task_postrun`/`task_failure` signal collectors, bearer-token/secret-protected `/metrics` + `/api/v1/health/metrics` endpoints (never logging SQL or PII), React `ErrorBoundary`, and `docs/monitoring.md`.

8. **[CRIT-08] Missing Seeded Guided Demo Experience & Interactive Onboarding**
   - **Evidence**: New registrants receive a clean workspace + starter demo connection, but empty History, Saved Queries, Recommendations, and Benchmarks views.
   - **Impact**: Portfolio reviewers evaluating the hosted or local demo must invent non-trivial SQL before seeing execution trees, R1–R10 diagnostics, or comparisons.
   - **Fix (Stage 7)**: Add an idempotent backend demo seeding/reset module (`demo_seed_service.py`), optional `/api/v1/workspaces/{id}/seed-demo` / read-restricted public demo endpoint/account flow (explicitly disabled for destructive ops and rate-limited), and an interactive 6-step in-app Onboarding Checklist component linking Connect -> Validate -> Analyze -> Execution Plan -> Recommendations -> Benchmarks.

### Medium Severity Findings

- **[MED-01] Multi-stage Slimming in `backend.Dockerfile`**: Moving compiler installation (`build-essential`) to a `builder` stage and copying `/opt/venv` (plus non-editable `/app/analyzer` wheel/install) removes compilers from runtime and cuts container image size and CVE surface.
- **[MED-02] Bloated `.dockerignore`**: Adding `.coverage*`, `frontend/test-results`, `frontend/playwright-report`, `.playwright-mcp`, `docs`, and `.github` keeps Docker build contexts small and prevents accidental inclusion of test artifacts.
- **[MED-03] Explicit `sourcemap: false` in Vite**: Setting `build.sourcemap = false` guarantees production bundles never emit accidental `.map` files unless explicitly enabled for debugging.
- **[MED-04] Tunable Database Pool & SSL Settings**: Parameterize `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_RECYCLE`, `DB_POOL_TIMEOUT`, and `APP_DB_SSLMODE` / `DEMO_DB_SSLMODE` in `config.py` and `database.py` for managed cloud Postgres compatibility.
- **[MED-05] Celery Shutdown & Broker Reliability**: Add `worker_cancel_long_running_tasks_on_connection_loss=True`, `result_expires=3600`, and `broker_transport_options={"visibility_timeout": 300}` in `celery_app.py`.
- **[MED-06] Minimal Workflow Token Permissions**: Add top-level `permissions: contents: read` on all GitHub Actions workflows and prevent untrusted fork PRs from accessing secrets or Docker push credentials.

---

## Sign-off Gate

Stages 2–6 directly resolve **CRIT-01 through CRIT-08** and **MED-01 through MED-06**. No cloud infrastructure provisioning or remote deployment will execute without explicit user approval of provider choice, secrets, and billing tier.

# QueryLens

**Advanced SQL Performance Analyzer & Database Optimization Platform**

- **Live Website**: [https://querylens-web-ts9a.onrender.com](https://querylens-web-ts9a.onrender.com) *(Free-tier portfolio deployment — allow 30–60s cold start if sleeping after 15 min idle)*
- **GitHub Repository**: [https://github.com/Ansh-Y/QueryLens](https://github.com/Ansh-Y/QueryLens)
- **Guided Interactive Demo**: Open [https://querylens-web-ts9a.onrender.com](https://querylens-web-ts9a.onrender.com) and click **Explore Guided Demo Workspace** (no registration required) to provision an isolated sandboxed workspace backed by the `500k+`-row synthetic PostgreSQL dataset.

QueryLens is a production-oriented PostgreSQL performance diagnostics platform built for software and database engineers. Instead of treating SQL optimization as black-box guesswork, QueryLens parses queries using real PostgreSQL C/libpg_query ASTs (`pglast`), executes isolated `EXPLAIN (SUMMARY, FORMAT JSON)` plans asynchronously via Celery/Redis (or bounded inline execution in `$0/month` free-demo mode), visualizes execution trees with post-order subtree hotspot scoring, runs deterministic optimization rules (`R1`–`R10`), and enforces strict workspace isolation via JWT authentication, RBAC, and non-superuser PostgreSQL Row-Level Security (RLS).

---

## Problem Statement

Developers routinely ship queries that pass functional tests locally yet degrade in production due to missing selective indexes, redundant sorting, `SELECT *` projection bloat, correlated subqueries, or deep `OFFSET` pagination. Raw `EXPLAIN` JSON output is difficult to interpret at scale, manual optimization lacks reproducible before/after benchmarking, and connecting arbitrary SQL analyzers directly to databases introduces severe SQL-injection and multi-tenant data leakage risks.

QueryLens solves this cleanly by separating the **Control Plane** (`querylens_app` with strict tenant RLS) from an isolated **Controlled Read-Only Data Plane** (`querylens_demo`), proving every optimization recommendation with inspectable PostgreSQL AST and execution-plan evidence.

---

## Key Features

- **PostgreSQL AST Validation & Structural Fingerprinting (`analyzer/parser/`)**:
  - Single-statement read-only `SELECT` & CTE enforcement using `pglast` (rejects stacked queries, DDL/DML, transaction control, writeable CTEs, locks, and unsafe side-effect functions).
  - Scope-aware AST literal normalization and SHA-256 structural fingerprinting (`customer_id = 100` ≡ `customer_id = 200`).
- **Execution Plan Tree, Subtree Metrics & Hotspot Scoring (`analyzer/execution_plan/`)**:
  - Asynchronous `EXPLAIN (SUMMARY, FORMAT JSON)` execution via Celery workers (`querylens_readonly`, `SET LOCAL TRANSACTION READ ONLY`, statement/lock timeouts).
  - Interactive React Flow node graph with O(V) post-order subtree cost aggregation, expensive branch attribution, buffer read/hit analysis, and per-node cost share inspection.
- **Deterministic Optimization Rule Engine `R1`–`R10` (`analyzer/optimizer/`)**:
  - `R1`: Selective sequential scan indexing opportunities (`pg_class` + `pg_indexes` aware)
  - `R2`: Expensive sort operators and ordered index opportunities
  - `R3`: Planner vs. actual row cardinality mismatches
  - `R4`: High-cost nested loop joins
  - `R5`: High shared buffer block reads
  - `R6`: Repeated expensive query fingerprints (frequency weighted by cost/runtime)
  - `R7`: `SELECT *` / `alias.*` wildcard projections (ignoring `COUNT(*)` and `EXISTS (SELECT *)`)
  - `R8`: AST- & plan-verified correlated subqueries (respecting Semi/Anti join decorrelation)
  - `R9`: Large `OFFSET` pagination with cursor/keyset rewrite guidance
  - `R10`: Unsuitable or redundant index detection without blind auto-DDL
- **Custom Algorithms & Data Structures (`analyzer/algorithms/`)**:
  - `LRUCache`: Hash map + doubly linked list providing O(1) lookups, evictions, and TTL expiration.
  - `TopKSlowQueries`: `IndexedMinHeap` updating O(log K) running slow-query leaderboards.
  - `SQLAutocompleteTrie`: Workspace-isolated schema prefix trie serving table/column suggestions in O(L).
  - `compute_subtree_metrics`: Post-order AST/plan tree rollup in O(V).
  - `SlidingWindowLatencyDetector`: Streaming Z-score & MAD outlier detection for latency regressions.
- **Multi-Tier Redis Caching, History, Saved Queries & Benchmarking**:
  - Two-tier cache (L1 LRU + L2 Redis) with monotonic workspace namespace generation tokens (`O(1)` invalidation).
  - Before/after benchmark comparisons strictly distinguishing planner cost estimates from measured runtime (`EXPLAIN ANALYZE` gated to `is_demo` + `allow_explain_analyze`).
- **Production Auth, RBAC, PostgreSQL RLS & Security Hardening**:
  - Argon2id (`pwdlib`) password hashing, PyJWT verification (`iss`, `aud`, `exp`, `jti`, `fid`), and SHA-256 rotating refresh cookies with automatic token-family reuse revocation.
  - Multi-workspace RBAC (`owner`, `admin`, `member`, `viewer`) + non-superuser PostgreSQL runtime role (`querylens_runtime`) with `SET LOCAL app.current_workspace_id` RLS policies.
  - Atomic Redis Lua sliding-window rate limiter (`429` + `Retry-After`), `413` streamed body caps, strict CORS allowlists, security headers, and log redaction.
- **Observability & Guided Interactive Demo**:
  - Structured JSON logs with `X-Request-ID`, SQLAlchemy pool gauges, cross-process Celery task counters, protected Prometheus `/metrics` & JSON `/api/v1/health/metrics`, frontend `ErrorBoundary`, and one-click sandboxed demo mode with a 6-step onboarding checklist.

---

## System Architecture

```mermaid
flowchart LR
    Browser["React 19 + TypeScript SPA (Monaco, React Flow, Recharts)"]
    Proxy["Nginx Reverse Proxy / Cloud CDN"]
    API["FastAPI Backend (PyJWT, RBAC, Lua Rate Limit, Metrics)"]
    Redis[("Redis 7 (Lua Limiter, L2 Cache, Celery Broker)")]
    Worker["Celery Worker (pglast AST, R1-R10 Engine, Plan Parser)"]
    AppDB[("PostgreSQL 16 Control Plane (querylens_app + RLS)")]
    DemoDB[("PostgreSQL 16 Synthetic Dataset (querylens_demo: 500k+ rows)")]

    Browser -->|"HTTPS + Bearer JWT + HttpOnly Cookie"| Proxy
    Proxy -->|"/api/* & /health"| API
    API <--> Redis
    API <-->|"querylens_runtime + SET LOCAL RLS"| AppDB
    API -->|"Enqueue Task"| Redis
    Redis --> Worker
    Worker -->|"EXPLAIN (SUMMARY, FORMAT JSON)"| DemoDB
    Worker --> AppDB
```

Deep-dive documentation & additional Mermaid sequence/flow diagrams:
- [System Architecture & 6 Mermaid Diagrams](docs/system-architecture.md)
- [Production Readiness Audit](docs/production-readiness-audit.md)
- [Cloud Architecture Comparison](docs/cloud-architecture-comparison.md)
- [Deployment Guide (Compose + Cloud PaaS)](docs/deployment-guide.md)
- [Database Reliability & Backups](docs/database-reliability.md)
- [Monitoring & Observability](docs/monitoring.md)
- [Security Architecture](docs/security.md)
- [API Documentation](docs/api-documentation.md)
- [Engineering & System Design Interview Guide](docs/interview-guide.md)

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, TypeScript 5.9, Vite 8, Tailwind CSS 4, Monaco Editor, React Flow (`@xyflow/react`), Recharts, Zustand, TanStack Query |
| **Backend API** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x Async (`psycopg3`), Alembic, PyJWT, Argon2id (`pwdlib`), Cryptography (Fernet) |
| **Analyzer Engine** | `pglast` (`libpg_query` PostgreSQL C parser), custom DSA library, deterministic rule engine (`R1`–`R10`) |
| **Async & Cache** | Celery 5, Redis 7 (Lua sliding-window rate limit, L2 distributed cache, message broker) |
| **Databases** | PostgreSQL 16 (`querylens_app` control plane with RLS + `querylens_demo` benchmark schema) |
| **Infra & QA** | Docker / Multi-stage Prod Compose, Nginx 1.27, GitHub Actions CI/CD, Pytest, Vitest, Playwright Chromium E2E, Locust |

---

## Screenshots

| Overview & 6-Step Guided Onboarding | SQL Workspace & React Flow Execution Tree |
|---|---|
| ![Overview Dashboard](docs/screenshots/dashboard-onboarding.png) | ![SQL Workspace Plan](docs/screenshots/sql-workspace-plan.png) |

| Evidence-Based R1–R10 Recommendations | Before / After Benchmark Comparison |
|---|---|
| ![Recommendations View](docs/screenshots/recommendations.png) | ![Benchmark Comparison](docs/screenshots/benchmarks.png) |

---

## Local Setup & Quick Start

### Prerequisites
- Docker & Docker Compose v2
- Python 3.12+ (with `.venv` or `uv`) & Node.js 24+ (for local unit/E2E runs)

### Development Quick Start
1. Copy the environment configuration and keep generated local secrets outside Git:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL (app + demo), Redis, FastAPI, Celery worker, and React dev server:
   ```bash
   docker compose up --build -d --wait
   ```
3. *(Optional)* Seed the full 50k/20k/100k/500k benchmark demo dataset if not initialized in `benchmark` mode:
   ```bash
   make seed-demo
   ```
4. Open the application:
   - **Frontend UI**: `http://localhost:5173` (Sign up at `/register`, sign in at `/login`, or click **Explore Guided Demo Workspace**)
   - **API Readiness**: `http://localhost:8000/api/v1/health/ready`
   - **OpenAPI Docs**: `http://localhost:8000/docs`

### Key Environment Variables

| Variable | Purpose | Production Requirement |
|---|---|---|
| `APP_ENV` | `development`, `staging`, or `production` | Enforces fail-fast security invariants when `production` |
| `APP_DB_PASSWORD` / `APP_RUNTIME_DB_PASSWORD` | Control-plane owner vs. restricted RLS role credentials | Must differ; runtime uses non-superuser `querylens_runtime` |
| `DEMO_DB_READONLY_PASSWORD` | Password for isolated read-only target `querylens_readonly` | Read-only SELECT only |
| `REDIS_PASSWORD` / `REDIS_URL` | Authenticated Redis broker, cache, and rate-limiter backend | Required in `docker-compose.prod.yml` (`volatile-lru`) |
| `CREDENTIAL_ENCRYPTION_KEY` | Fernet symmetric key encrypting stored connection passwords | Generate with `Fernet.generate_key()` |
| `JWT_SECRET_KEY` | Signing secret for HS256 access tokens (`>= 32` bytes) | Generate with `secrets.token_urlsafe(48)` |
| `COOKIE_SECURE` / `COOKIE_SAMESITE` | Refresh cookie transport policy | `COOKIE_SECURE=true` required when `APP_ENV=production` |
| `METRICS_BEARER_TOKEN` | Bearer token protecting `/metrics` & `/health/metrics` | Recommended strong random secret |
| `CORS_ORIGINS` | Allowed browser origins | Explicit HTTPS origins only in production |

See [.env.example](.env.example) and [.env.production.example](.env.production.example) for complete defaults.

---

## API Overview

All application endpoints live under `/api/v1` (except `/health` and protected Prometheus `/metrics`):

- **Auth & Identity**: `POST /auth/register`, `POST /auth/login`, `POST /auth/demo`, `POST /auth/refresh`, `POST /auth/logout`, `GET /users/me`
- **Workspaces & RBAC**: `GET/POST /workspaces`, `GET/PATCH/DELETE /workspaces/{id}`, `GET/POST /workspaces/{id}/members`, `PATCH/DELETE /workspaces/{id}/members/{user_id}`, `POST /workspaces/{id}/seed-demo`
- **Connections**: `GET /connections`, `POST /connections/{id}/test`
- **SQL Analysis & Telemetry**: `POST /queries/validate`, `POST /queries/analyze`, `GET /queries/jobs/{id}`, `GET /queries/{id}/plan`, `GET /queries/{id}/recommendations`, `GET /queries/history`, `GET /queries/autocomplete`
- **Saved Queries & Benchmarks**: `GET/POST /saved-queries`, `GET/PATCH/DELETE /saved-queries/{id}`, `GET/POST /benchmarks`, `GET /benchmarks/{id}`
- **Observability**: `GET /health`, `GET /api/v1/health/ready`, `GET /api/v1/health/cache`, `GET /api/v1/health/worker`, `GET /api/v1/health/metrics`, `GET /metrics`

Full schemas and examples: [API Documentation](docs/api-documentation.md).

---

## Security Architecture

1. **Zero SQL Execution Beyond Controlled `SELECT`**: `pglast` AST parser blocks non-SELECT statements, multi-statement strings, writeable CTEs, locking clauses, and side-effecting admin functions before queuing; workers run under `SET LOCAL TRANSACTION READ ONLY` + `statement_timeout`.
2. **Defense-in-Depth Multi-Tenancy**: Every tenant endpoint requires verified JWT identity + PostgreSQL `WorkspaceMember` RBAC check + transaction-local `SET LOCAL app.current_workspace_id` executed by `NOSUPERUSER` role `querylens_runtime` with PostgreSQL RLS across all 6 workspace tables.
3. **Token & Cookie Hardening**: Access JWTs live strictly in client React memory (never `localStorage`); rotating opaque refresh tokens travel only via `HttpOnly` `SameSite` cookies and trigger full session-family revocation on reuse.
4. **Abuse & Payload Protection**: Atomic Redis Lua sliding-window limiters (`10/min` auth, `120/min` API, `20/min` heavy analysis) with `trusted_proxy_ips` spoofing guard, pure-ASGI 1 MiB body-size enforcement (`413`), hardened Nginx CSP/frame headers, and log secret redaction.

---

## DSA & Benchmark Highlights

Micro-benchmarks (`analyzer/` & live Docker Compose stack):

| Component / DSA | Complexity & Design | Measured Result |
|---|---|---|
| **SQL Fingerprinting** | Single-pass `pglast` AST literal walker + SHA-256 | **`~0.73 ms`/query** (`3.65 ms` per 5-query batch) |
| **Plan Parser & Hotspots** | Single-pass tree builder + post-order O(V) traversal | **`~0.38 ms`/plan** (`1.89 ms` per 5-plan batch) |
| **`LRUCache`** | Hash map + doubly linked list | **`4.32x` faster** than list-based baseline (20k ops) |
| **`TopKSlowQueries`** | Indexed Min-Heap (`O(log K)` updates, `O(1)` membership) | **`3.13x` faster** than dict + full sort (50k events) |
| **`SQLAutocompleteTrie`** | Workspace-scoped prefix trie (`O(L)` prefix search) | **`6.44x` faster** than linear scan (5k tables) |
| **Locust API Load Test** | 12 concurrent users, 1,066 mixed requests | **`26 ms` p95** latency, **`0.00%` error rate**, `54.05 RPS` |

See [Benchmarks Report](docs/benchmarks.md) and Stage 9 QA metrics below.

---

## Testing & Verification Commands

```bash
# Lint, formatting, and strict static types (Ruff, Mypy, ESLint, tsc)
make lint

# Unit & security tests (Analyzer + Backend Pytest + Frontend Vitest)
make test

# Live PostgreSQL (RLS) + Redis + Celery integration & live security suites
make test-integration

# Headless Chromium Playwright E2E suite (auth, RBAC, isolation, analysis, benchmarks)
make test-e2e

# Automated PostgreSQL backup
make db-backup
```

---

## Deployment Instructions

Choose between local/VPS **Production Docker Compose** (`docker-compose.prod.yml`), **Cloud PaaS** (`render.yaml`), or the **\$0/Month Free-Tier Portfolio Blueprint** (`infrastructure/deploy/render.free.yaml`):
- **Live Cloud Topology**: Render Static Site (`https://querylens-web-ts9a.onrender.com`, proxying `/api/*` same-origin) + Render Free Docker Web Service (`QUERY_EXECUTION_MODE=free_demo`, `CELERY_ENABLED=false`, `REDIS_ENABLED=false`) + Dual **Neon Free PostgreSQL 16** projects (`querylens_app` control plane with RLS + `querylens_demo` `79 MB` benchmark dataset).
- Step-by-step guides & limitations: [Free-Tier Deployment Guide](docs/free-tier-deployment-guide.md), [Free-Tier Limitations](docs/free-tier-limitations.md), [Full Deployment Guide](docs/deployment-guide.md), and [Cloud Architecture Comparison](docs/cloud-architecture-comparison.md).

---

## Known Limitations

- **PostgreSQL Dialects Only**: QueryLens relies on PostgreSQL's native `libpg_query` (`pglast`) parser and `EXPLAIN (FORMAT JSON)` format; MySQL, SQLite, and SQL Server execution plans are out of scope.
- **Controlled Demo Connections Only by Default**: Arbitrary remote production PostgreSQL hosts are blocked unless explicitly added to `ALLOWED_TARGET_HOSTS`, preventing SSRF or accidental load against external production databases.
- **Planner-Only Comparisons Without Controlled `EXPLAIN ANALYZE` Flag**: Cost deltas reflect PostgreSQL optimizer units rather than wall-clock runtime unless a controlled demo connection explicitly enables `allow_explain_analyze=true` (`false` in the public demo).
- **Free-Tier Demo Hosting Constraints**:
  - **Cold Starts**: The free Render Web Service spins down after 15 min idle (`~30–60s` cold wake), and Neon Free computes auto-suspend after 5 min idle (`~0.5–2s` wake).
  - **Bounded Inline Execution (`CELERY_ENABLED=false`)**: No always-on Celery worker runs on the free tier; `free_demo` bounds concurrent `EXPLAIN` requests (`max=2`) with active PostgreSQL query cancellation (`15s` timeout).
  - **In-Memory Cache & Rate Limits (`REDIS_ENABLED=false`)**: Per-process L1 `LRUCache` and bounded (5,000-key) in-memory sliding-window rate limits reset upon container restart or idle spin-down.
  - **Database Quotas**: Hosted on two Neon Free `1 GB` / `100` CU-hour/month PostgreSQL projects (`querylens_demo` benchmark seed uses `79 MB`).

# QueryLens Free-Tier Limitations & Architectural Trade-Offs

> **Verification Scope**: Infrastructure quotas below reflect published provider limits for Neon Free, Upstash Free, and Render Free at audit time. Runtime compatibility behavior of `free_demo` mode, `rediss://` pooling, Postgres RLS, and dual Neon bootstrap SQL was verified **locally only** (no external cloud accounts or deployments were created).

---

## 1. Stage 1 Incompatibilities Found in Existing `render.yaml`

Auditing the Phase 6 production Blueprint (`infrastructure/deploy/render.yaml`) revealed why it cannot be deployed unchanged at `$0/month`:

1. **Paid Background Worker (`plan: starter`)**: Render does not offer a free tier for `type: worker` services (cheapest worker plan starts at `$7/month`).
2. **Expiring Free Database**: Render Free Managed PostgreSQL expires after 30 days, whereas Neon Free projects persist within free quotas without a 30-day hard teardown.
3. **Celery + Upstash Command Exhaustion**: Celery workers continuously emit `BRPOP`, heartbeat, and gossip polling commands even when idle—rapidly exhausting Upstash Free's `500,000` commands/month limit.
4. **Hardcoded Container Port & Multi-Worker Memory**: Existing `CMD` hardcoded `--port 8000` and `--workers 2`, whereas Render Web Services inject dynamic `$PORT` (`10000`) and cap Free instances at `512 MB` RAM (where `2` workers consumed `~216 MB` base RSS).
5. **Cross-Site Cookie Policy (`SameSite=Lax` vs PSL Subdomains)**: Render assigns `*.onrender.com`, which is on the Mozilla Public Suffix List (cross-site between Static Site and Web Service). `COOKIE_SAMESITE=lax` blocks browser `ql_refresh_token` cookies across reloads unless switching to `COOKIE_SAMESITE=none` + `COOKIE_SECURE=true` with explicit Origin/Referer CSRF defense.
6. **CIDR Reverse-Proxy IP Matching & Override URL Parsing**: Exact string matching in `TRUSTED_PROXY_IPS` failed on CIDR proxy ranges (`10.0.0.0/8`), and starter DB connection seeding read discrete `DEMO_DB_*` fields instead of `DEMO_DATABASE_URL`.

---

## 2. Free-Tier Provider Quotas & Constraints

| Service | Provider Tier | Published Quotas & Constraints | Impact on QueryLens |
|---|---|---|---|
| **Frontend** | **Render Static Site** | `$0/mo`, CDN-backed static assets, zero idle spin-down | Full SPA runs cleanly; builds via `npm ci && npm run build` |
| **Backend API** | **Render Free Web Service** | `$0/mo`, **512 MB RAM**, shared CPU, **15-min idle spin-down** (`30–60s` cold start), `750` instance hours/month, **no free worker tier** | Single Uvicorn worker (`UVICORN_WORKERS=1`) binding `$PORT`; runs `QUERY_EXECUTION_MODE=free_demo` safely within 512 MB |
| **Control Plane DB** | **Neon Free (Project #1)** | `$0/mo`, **1 GB storage**, `100` CU-hours/mo, **5-min idle auto-suspend** (`0.5–2s` wake), `5 GB` egress | Measured app DB baseline usage: `11 MB` (`~1%` of 1 GB quota) |
| **Demo Target DB** | **Neon Free (Project #2)** | `$0/mo`, **1 GB storage**, `100` CU-hours/mo, isolated role `querylens_readonly` | Full 670,000-row benchmark seed (`02_seed_benchmark.sql`) measured **`80 MB`** (`~8%` of 1 GB quota) |
| **Cache / Rate Limit (Optional)** | **Upstash Free Redis** | `$0/mo`, **500,000 commands/mo**, `250 MB` RAM, mandatory TLS (`rediss://`) | **Compatible ONLY with Celery disabled**; runs rate limiter + L2 cache (`~1–2` commands/request) |

---

## 3. Features Disabled or Degraded in `free_demo` Mode

| Feature | Full Docker Compose Mode (`celery`) | Free-Demo Mode (`free_demo`) | Notes & Trade-Off |
|---|---|---|---|
| **SQL AST Validation & Fingerprinting** | Enabled (`pglast`) | **Enabled (`pglast`)** | Identical security & AST guarantees |
| **PostgreSQL `EXPLAIN` & `R1`–`R10` Rules** | Async Celery Worker | **Bounded Inline Executor** (`asyncio.Semaphore(2)`, `15s` timeout) | No background worker queue needed; `POST /queries/analyze` executes inline and returns `"completed"` / `"failed"` / `"timed_out"` directly while preserving `/queries/jobs/{id}` contract |
| **Celery Worker (`ping`, retries)** | Enabled (`concurrency=2`) | **Disabled (`CELERY_ENABLED=false`)** | `/api/v1/health/worker` returns HTTP `200` `{"status": "disabled", "mode": "free_demo"}` instead of false alerts |
| **Redis Cache & Lua Rate Limiter** | Redis 7 always on | **In-Memory Default (`REDIS_ENABLED=false`) OR Optional Upstash TLS (`rediss://`)** | Single-node `LRUCache` + LRU-bounded (5,000-key) in-memory sliding windows also act as fallback on `RedisError` (e.g., Upstash quota exhaustion); in-memory windows reset on container restart or 15-min idle spin-down |
| **Cross-Origin Refresh Persistence (`*.onrender.com`)** | Same-origin Nginx `/api` proxy | **Cross-site PSL origins (`COOKIE_SAMESITE=none`) unless using Same-Origin Rewrite proxy** | **Browser risk**: Safari (macOS/iOS ITP), Brave, and strict 3rd-party-cookie blockers drop cross-site `ql_refresh_token` cookies on reload even with valid CSRF checks; use the Render Static Site `/api/*` Rewrite rule (`VITE_API_BASE_URL=/api/v1`) or sibling custom subdomains for Safari persistence |
| **Render `preDeployCommand` Migrations** | Separate pre-deploy/init step | **Boot-time migration (`RUN_MIGRATIONS=true`)** | Render Free does not support `preDeployCommand`; `entrypoint-backend.sh` runs idempotent `alembic upgrade head` on startup |
| **Cold Start Response Time** | Always warm locally | **30–60s first request after 15-min idle** (Render) + **~1–2s Neon DB wake** | Acceptable for portfolio demonstration; avoided on Static Site frontend |
| **`EXPLAIN ANALYZE` Runtime Benchmarks** | Disabled unless explicitly enabled | **Disabled (`allow_explain_analyze=false`)** | Prevents expensive arbitrary query runtime exhaustion on shared free Neon CU-hours |

---

## 4. Verification Status: Local vs. Cloud Pending

- **Locally Verified**:
  - Multi-stage `backend.prod.Dockerfile` with dynamic `$PORT` binding and `UVICORN_WORKERS=1`/`2`.
  - Bounded `free_demo` inline `EXPLAIN` execution, timeout handling, L1 cache & in-memory rate-limit fallbacks, CIDR proxy extraction, cross-origin CSRF rejection (`403`), and `DEMO_DATABASE_URL` URI parsing.
  - Standalone Neon initialization SQL scripts (`neon_init_app.sql`, `neon_init_demo.sql`) executed against local Postgres 16 containers.
  - Exact database sizes (`querylens_demo`: `80 MB`; `querylens_app`: `11 MB`).
- **Pending Cloud Verification** (cannot run until user approves & provisions services):
  - Live TLS handshake latency and `500k/mo` command burn rate against a hosted Upstash Free `rediss://` endpoint.
  - Actual Render Free `512 MB` RSS headroom under concurrent browser cold-starts and Neon compute wake-up (`0.5–2s`).
  - Live browser cross-origin cookie behavior (`COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`) between `https://<web>.onrender.com` and `https://<api>.onrender.com`.

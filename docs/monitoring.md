# QueryLens Monitoring & Observability Guide

QueryLens implements lightweight, privacy-safe runtime observability with zero external SaaS cost dependencies while remaining compatible with standard Prometheus and JSON log collectors.

---

## 1. Backend Telemetry & Endpoints

| Endpoint | Auth Requirement | Purpose |
|---|---|---|
| `GET /health` | Public | Fast API liveness probe (no external DB/Redis calls) |
| `GET /api/v1/health/ready` | Public | Concurrent readiness probe for `app_db`, `demo_db`, and `redis` with per-dependency latency (`200 ready` / `503 degraded`) |
| `GET /api/v1/health/cache` | Public | L1 LRU & Redis L2 hit/miss, invalidation, and Redis error counters |
| `GET /api/v1/health/worker` | Public | Live Celery worker `ping` check (`200 up` / `503 down`) + aggregate job completion counters |
| `GET /api/v1/health/metrics` | **Protected** (`Bearer <METRICS_BEARER_TOKEN>` or User JWT) | Structured JSON snapshot of HTTP request latencies (`avg`, `p50`, `p95`, histogram buckets), 4xx/5xx error rate, SQLAlchemy pool usage (`size`, `checked_out`, `checked_in`, `overflow`), cache stats, and Celery task stats |
| `GET /metrics` | **Protected** (`Bearer <METRICS_BEARER_TOKEN>` or User JWT) | Prometheus text format (`0.0.4`) exposition (`querylens_http_requests_total`, `querylens_http_request_duration_ms_bucket`, `querylens_db_pool_connections`, `querylens_cache_events_total`, `querylens_celery_jobs_total`) |

### Privacy & Cardinality Guarantees
- HTTP route labels normalize to Starlette route templates (`/api/v1/queries/{query_run_id}/plan`) or `/unmatched` — raw UUIDs and query parameters never pollute metric series.
- **Zero SQL text, user emails, passwords, refresh tokens, or Authorization headers** are ever emitted in `/metrics` or `/api/v1/health/metrics`.
- Nginx (`infrastructure/nginx/nginx.prod.conf`) only exposes `/api/` and `/health` publicly; `/metrics` remains restricted to authenticated scrapers on internal port `8000` (or via explicit `METRICS_BEARER_TOKEN`).

---

## 2. Structured JSON Logging & Request Correlation

- `RequestIDMiddleware` (`backend/app/middleware/request_id.py`) accepts or generates `X-Request-ID`, propagates it across Python `ContextVar`, and attaches it to responses.
- `observability_middleware` (`backend/app/middleware/security.py`) measures request execution time (`duration_ms`) and logs structured `http_request` access records.
- `JsonLogFormatter` (`backend/app/core/logging.py`) serializes single-line JSON and runs `redact_sensitive_text` over all messages and stack traces (masking `Bearer ...`, Postgres passwords, and token values).

---

## 3. Celery Worker & PostgreSQL Pool Metrics

- `analyze_query_task` (`backend/app/workers/tasks.py`) records cross-process outcome counts (`completed`, `failed`, `timed_out`) and cumulative runtime milliseconds in a single Redis hash (`ql:v1:metrics:worker`, fail-soft fallback in memory).
- SQLAlchemy connection pool utilization (`size`, `checked_in`, `checked_out`, `overflow`) is sampled directly from `async_app_engine.pool` and `async_demo_engine.pool`.

---

## 4. Frontend Client Error Boundary

- `ErrorBoundary` (`frontend/src/components/common/ErrorBoundary.tsx`) catches React render exceptions across all routes and renders an isolated recovery UI (`Try Again` / `Reload Page`) without clearing backend state.
- `captureClientError` (`frontend/src/utils/telemetry.ts`) can optionally ship non-sensitive crash metadata (`message`, `route`, `timestamp`, trimmed `componentStack`) when `VITE_ERROR_TRACKING_ENDPOINT` is configured—never sending tokens or SQL text.

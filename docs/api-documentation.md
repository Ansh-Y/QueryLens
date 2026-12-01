# QueryLens API Documentation

Base Path: `/api/v1`

OpenAPI interactive documentation is exposed in development at `/docs` and `/redoc` (schema at `/openapi.json`).

---

## Implemented Endpoints (Phases 1–3)

### Health & Readiness

#### `GET /health`
Root liveness probe for container orchestrators and load balancers.

#### `GET /api/v1/health`
Versioned API liveness check.

#### `GET /api/v1/health/ready`
Dependency readiness probe verifying live connectivity to `app_db`, `demo_db`, and `redis`. Returns `200 OK` when ready or `503 Service Unavailable` when degraded.

---

### Connections

#### `GET /api/v1/connections`
Provisions (idempotently) and returns active allowlisted target database connections for the workspace. Credential fields (`username`, `encrypted_password`) are strictly omitted from responses.

---

### Query Validation, Analysis, Plans & Recommendations

All query retrieval routes (`/jobs/{id}`, `/{id}/plan`, `/{id}/recommendations`) accept an optional `X-Workspace-Id` header (defaulting to the active demo workspace when omitted) and enforce workspace isolation (`403 Forbidden` on mismatch).

#### `POST /api/v1/queries/validate`
Parses and validates a single read-only PostgreSQL `SELECT` query via `pglast`, computes its AST-normalized structural template, and generates a 64-character SHA-256 `sql_fingerprint`.
- **Request**: `{"sql": "SELECT id, email FROM customers WHERE tier = 'pro';"}`
- **200 OK**: `is_valid`, `normalized_sql`, `sql_fingerprint`, `normalized_template`, `metadata`, `errors`

#### `POST /api/v1/queries/analyze`
Validates SQL via `pglast`, computes `sql_fingerprint`, checks connection allowlist (`is_demo=True`, host in `ALLOWED_TARGET_HOSTS`), persists a `query_runs` record, and dispatches Celery task `querylens.queries.analyze`. Honors optional `Idempotency-Key` header or body `idempotency_key`.
- **202 Accepted**: `{"job_id": "<uuid>", "query_run_id": "<uuid>", "connection_id": "<uuid>", "status": "queued", "sql_fingerprint": "<sha256>", "celery_task_id": "...", "metadata": {...}}`
- **422 Unprocessable Content**: SQL validation failure with structured error codes.
- **403 Forbidden**: Non-demo or non-allowlisted target connection.

#### `GET /api/v1/queries/jobs/{id}`
Polls lifecycle status (`pending`, `queued`, `running`, `completed`, `failed`, `timed_out`), `sql_fingerprint`, and planner timing/cost metrics.
- **200 OK** / **403 Forbidden** / **404 Not Found**

#### `GET /api/v1/queries/{id}/plan`
Returns the persisted raw PostgreSQL `EXPLAIN (SUMMARY, FORMAT JSON)` payload (`raw_plan_json`), `sql_fingerprint`, and normalized React Flow tree/hotspot metrics (`normalized_tree_json`).
- **200 OK** / **403 Forbidden** / **404 Not Found** / **409 Conflict** (still running) / **422 Unprocessable Content** (failed)

#### `GET /api/v1/queries/{id}/recommendations`
Returns persisted evidence-backed optimization recommendations (`R1`–`R5`) sorted by severity and confidence, alongside rule evaluation diagnostics (`triggered`, `passed`, `insufficient_evidence`).
- **200 OK**: `query_run_id`, `workspace_id`, `status`, `sql_fingerprint`, `recommendations` (`id`, `rule_id`, `category`, `severity`, `title`, `explanation`, `evidence`, `suggested_action`, `trade_offs`, `confidence_score`, `created_at`), `diagnostics`, `total_count`
- **403 Forbidden** / **404 Not Found** / **409 Conflict** (analysis still in flight)

---

## Planned Endpoints (Phases 4–5)

- **Authentication**: `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /users/me`
- **Workspaces**: `POST /workspaces`, `GET /workspaces`, `GET /workspaces/{id}`, `POST /workspaces/{id}/members`
- **Database Connections**: `POST /connections`, `POST /connections/{id}/test`, `DELETE /connections/{id}`
- **Query History & Saved Queries**: `GET /queries/history`, `POST /queries/save`
- **Benchmarks**: `POST /benchmarks`, `GET /benchmarks/{id}`, `GET /benchmarks/{id}/compare`, `GET /benchmarks/history`

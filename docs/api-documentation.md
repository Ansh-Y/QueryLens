# QueryLens API Documentation

Base Path: `/api/v1`

OpenAPI interactive documentation is exposed in development at `/docs` and `/redoc` (schema at `/openapi.json`).

---

## Implemented Endpoints (Phase 1 & Phase 2)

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

### Query Validation & Analysis

#### `POST /api/v1/queries/validate`
Parses and validates a single read-only PostgreSQL `SELECT` query via `pglast`. Rejects invalid syntax, multi-statement input, DML/DDL/transaction control, writeable CTEs, locking clauses, `SELECT INTO`, system catalog tables, and non-allowlisted functions.
- **Request**: `{"sql": "SELECT id, email FROM customers LIMIT 10;"}`
- **200 OK**:
  - `is_valid`: boolean
  - `normalized_sql`: AST-reconstructed single `SELECT` query without trailing semicolon
  - `metadata`: extracted `tables`, `cte_names`, `columns`, `joins`, clause flags
  - `errors`: structured list of `{code, message, location}`

#### `POST /api/v1/queries/analyze`
Validates SQL via `pglast`, checks connection allowlist (`is_demo=True`, host in `ALLOWED_TARGET_HOSTS`), persists a `query_runs` record, and dispatches Celery task `querylens.queries.analyze`. Honors optional `Idempotency-Key` header or body `idempotency_key`.
- **Request**: `{"sql": "...", "connection_id": "<uuid-optional>", "idempotency_key": "<optional>"}`
- **202 Accepted**: `{"job_id": "<uuid>", "query_run_id": "<uuid>", "connection_id": "<uuid>", "status": "queued", "celery_task_id": "...", "metadata": {...}}`
- **422 Unprocessable Content**: SQL validation failure with structured error codes.
- **403 Forbidden**: Non-demo or non-allowlisted target connection.

#### `GET /api/v1/queries/jobs/{id}`
Polls lifecycle status (`pending`, `queued`, `running`, `completed`, `failed`, `timed_out`) and summary planner metrics (`planning_time_ms`, `total_cost`, `has_plan`, `error_message`).
- **200 OK** / **404 Not Found**

#### `GET /api/v1/queries/{id}/plan`
Returns the persisted raw PostgreSQL `EXPLAIN (SUMMARY, FORMAT JSON)` payload (`raw_plan_json`) and normalized React Flow tree/metrics (`normalized_tree_json`).
- **200 OK**: Complete plan payload with `nodes`, `edges`, `root`, `summary`.
- **404 Not Found**: Query run does not exist.
- **409 Conflict**: Job is still `pending`, `queued`, or `running`.
- **422 Unprocessable Content**: Job failed or timed out before producing a plan.

---

## Planned Endpoints (Phases 3–5)

- **Authentication**: `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /users/me`
- **Workspaces**: `POST /workspaces`, `GET /workspaces`, `GET /workspaces/{id}`, `POST /workspaces/{id}/members`
- **Database Connections**: `POST /connections`, `POST /connections/{id}/test`, `DELETE /connections/{id}`
- **Query Analysis & History**: `GET /queries/{id}/recommendations`, `GET /queries/history`, `POST /queries/save`
- **Benchmarks**: `POST /benchmarks`, `GET /benchmarks/{id}`, `GET /benchmarks/{id}/compare`, `GET /benchmarks/history`

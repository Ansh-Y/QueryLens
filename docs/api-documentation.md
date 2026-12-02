# QueryLens API Documentation

Base Path: `/api/v1`

OpenAPI interactive documentation is exposed in development at `/docs` and `/redoc` (schema at `/openapi.json`).

---

## Implemented Endpoints (Phases 1–4)

### Health, Readiness & Cache Telemetry

#### `GET /health`
Root liveness probe for container orchestrators and load balancers.

#### `GET /api/v1/health`
Versioned API liveness check.

#### `GET /api/v1/health/ready`
Dependency readiness probe verifying live connectivity to `app_db`, `demo_db`, and `redis`. Returns `200 OK` when ready or `503 Service Unavailable` when degraded.

#### `GET /api/v1/health/cache`
Returns L1 in-memory `LRUCache` and L2 Redis hit/miss counters, invalidation counts, error counts, and computed hit rates (`l1_hit_rate`, `redis_hit_rate`, `overall_hit_rate`). No credentials or query payloads are exposed.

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
Returns persisted evidence-backed optimization recommendations (`R1`–`R10`) sorted by severity and confidence, alongside rule evaluation diagnostics (`triggered`, `passed`, `insufficient_evidence`). Responses are cached per workspace (`TTL = 300s`).
- **200 OK**: `query_run_id`, `workspace_id`, `status`, `sql_fingerprint`, `recommendations` (`id`, `rule_id`, `category`, `severity`, `title`, `explanation`, `evidence`, `suggested_action`, `trade_offs`, `confidence_score`, `created_at`), `diagnostics`, `total_count`
- **403 Forbidden** / **404 Not Found** / **409 Conflict** (analysis still in flight)

#### `GET /api/v1/queries/history`
Returns paginated, workspace-isolated execution history along with `TopKSlowQueries` (`IndexedMinHeap`, `K=5`) and trailing latency anomalies (`SlidingWindowLatencyDetector`).
- **Query Params**: `page`, `page_size`, `status`, `fingerprint`, `search`, `date_from`, `date_to`, `sort_by` (`created_at`, `execution_time_ms`, `total_cost`, `planning_time_ms`), `sort_order` (`asc`, `desc`).
- **Response**: `items` (`query_run_id`, `connection_id`, `connection_name`, `sql_preview`, `sql_fingerprint`, `status`, `planning_time_ms`, `execution_time_ms`, `total_cost`, `recommendation_count`, `has_plan`, timestamps — strictly omitting DB secrets), `top_slow_queries`, `latency_spikes`, `total_count`, `total_pages`.

#### `GET /api/v1/queries/autocomplete`
Returns workspace-isolated prefix suggestions powered by `SQLAutocompleteTrie` combining PostgreSQL keywords/functions, public schema tables/columns of the workspace's active demo connection, and workspace `saved_queries` titles.
- **Query Params**: `prefix`, `connection_id` (optional), `limit` (`1..50`).
- **403 Forbidden**: Returned if `connection_id` belongs to another workspace.

---

### Saved Queries

All routes honor optional `X-Workspace-Id` and enforce strict workspace ownership (`403 Forbidden` across workspaces). SQL inputs on `POST` and `PATCH` are validated through `pglast` read-only `SELECT` AST checks (`422` on DDL/DML/syntax error).

- **`GET /api/v1/saved-queries`**: Paginated workspace search (`search`, `page`, `page_size`).
- **`POST /api/v1/saved-queries`**: Validate SQL, compute SHA-256 `sql_fingerprint`, and persist reusable query (`201 Created`).
- **`GET /api/v1/saved-queries/{id}`**: Fetch single saved query (`200 OK` / `403` / `404`).
- **`PATCH /api/v1/saved-queries/{id}`**: Partial update (`title`, `description`, `sql_text`, `connection_id`, `tags`), recomputing fingerprint when SQL changes (`200 OK` / `403` / `404` / `422`).
- **`DELETE /api/v1/saved-queries/{id}`**: Remove saved query (`204 No Content` / `403` / `404`).

---

### Benchmarks

Compare before/after query plans and performance deltas without executing DDL or auto-applying suggested indexes.

- **`POST /api/v1/benchmarks`**: Accept either (`baseline_query_run_id`, `optimized_query_run_id`) or (`baseline_sql`, `optimized_sql`) plus `name`, `optimization_label`, `notes`, and `execution_mode` (`"explain"` default, `"explain_analyze"` permitted ONLY on approved demo targets where `allow_explain_analyze=True`; otherwise `403 Forbidden`). Returns `201 Created` with `baseline_metrics`, `optimized_metrics`, and `delta_summary` keeping planner cost distinct from measured runtime (`metric_basis: "planner_estimate" | "measured_runtime"`).
- **`GET /api/v1/benchmarks`**: Paginated workspace benchmark comparisons (`page`, `page_size`, cached with generation invalidation).
- **`GET /api/v1/benchmarks/{id}`**: Fetch a single benchmark comparison (`200 OK` / `403` / `404`).

---

## Planned Endpoints (Phase 5)

- **Authentication**: `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /users/me`
- **Workspaces**: `POST /workspaces`, `GET /workspaces`, `GET /workspaces/{id}`, `POST /workspaces/{id}/members`
- **Database Connections**: `POST /connections`, `POST /connections/{id}/test`, `DELETE /connections/{id}`

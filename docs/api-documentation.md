# QueryLens API Documentation

Base Path: `/api/v1`

OpenAPI interactive documentation is exposed in development at `/docs` and `/redoc` (schema at `/openapi.json`).

---

## Implemented Endpoints (Phases 1–5)

### Authentication & Current User

Authentication endpoints use Argon2id password hashing, signed short-lived JWT access tokens (`Authorization: Bearer <token>`), and `HttpOnly` `SameSite=Lax` `/api/v1/auth`-scoped rotating refresh cookies (`ql_refresh_token`). Refresh token secrets and password hashes are never returned in JSON response bodies.

- **`POST /api/v1/auth/register`**: Validate normalized email, display name, and password complexity (`>= 10` chars with upper/lower/digit/symbol), hash password with Argon2id, provision an isolated personal workspace (`owner` role) + controlled demo connection, issue Bearer JWT + refresh cookie (`201 Created` / `409 Conflict` duplicate / `422` weak password / `429` rate limit).
- **`POST /api/v1/auth/login`**: Constant-time password verification returning identical `401 Invalid email or password.` for missing, inactive, or wrong-password accounts (`200 OK` / `401 Unauthorized` / `429` rate limit).
- **`POST /api/v1/auth/refresh`**: Accepts cookie (or optional JSON `refresh_token`), locks row `FOR UPDATE`, rotates refresh token, detects reuse and revokes the entire token `family_id` on replay (`200 OK` / `401 Unauthorized` / `429`).
- **`POST /api/v1/auth/logout`**: Revokes active session token family (invalidating both refresh tokens and active session JWTs) and clears the refresh cookie (`200 OK`).
- **`GET /api/v1/users/me`**: Returns authenticated user profile (`id`, `email`, `full_name`, `is_active`, `default_workspace_id`, `workspaces[]`) (`200 OK` / `401`).

---

### Workspaces & RBAC Memberships

All endpoints require `Authorization: Bearer <token>`. Roles: `owner` > `admin` > `member` > `viewer`.

- **`GET /api/v1/workspaces`**: List workspaces where caller holds membership (`200 OK` / `401`).
- **`POST /api/v1/workspaces`**: Create workspace (`owner` membership + isolated demo `DBConnection`) (`201 Created` / `422`).
- **`GET /api/v1/workspaces/{id}`**: Workspace details (`viewer`+; `403` for non-members, `404` if missing).
- **`PATCH /api/v1/workspaces/{id}`**: Update workspace name (`owner` or `admin`; `403` for `member`/`viewer`).
- **`DELETE /api/v1/workspaces/{id}`**: Delete workspace permanently (`owner` only; `403` otherwise; `204 No Content`).
- **`GET /api/v1/workspaces/{id}/members`**: List workspace members and roles (`viewer`+).
- **`POST /api/v1/workspaces/{id}/members`**: Invite existing user by email + role (`owner` or `admin`; `admin` cannot assign `owner` -> `403`; `404` unknown user; `409` duplicate member; `201 Created`).
- **`PATCH /api/v1/workspaces/{id}/members/{user_id}`**: Change member role (`owner`/`admin` with escalation guards; blocks demoting last `owner` -> `400`).
- **`DELETE /api/v1/workspaces/{id}/members/{user_id}`**: Remove member (`owner`/`admin`; `admin` cannot remove `owner`; blocks removing last `owner` -> `400`; `204 No Content`).

---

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

All connection routes require `Authorization: Bearer <token>` and verified workspace membership (`CONNECTIONS_READ`).

#### `GET /api/v1/connections`
Provisions (idempotently within the active workspace) and returns active allowlisted target database connections. Credential fields (`username`, `encrypted_password`) are strictly omitted.

#### `POST /api/v1/connections/{id}/test`
Executes a read-only (`SET LOCAL TRANSACTION READ ONLY`, `SELECT 1`) health check against the allowlisted demo target connection belonging to the active workspace, returning connection status and latency in milliseconds (`200 OK` / `403` / `404`).

---

### Query Validation, Analysis, Plans & Recommendations

All `/queries/*` routes require Bearer JWT auth, verified membership via `X-Workspace-Id` (or caller's default workspace when omitted; `403 Forbidden` if not a member, `404` if workspace missing), and rate limiting (`X-RateLimit-*`, `429` + `Retry-After`). Mutating analysis submission (`POST /queries/analyze`) requires `member`+ role (`viewer` receives `403`) and enforces the per-user heavy-operation limiter.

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

All routes require Bearer JWT auth and verified workspace membership (`viewer`+ on `GET`; `member`+ on `POST`, `PATCH`, `DELETE`). SQL inputs on `POST` and `PATCH` are validated through `pglast` read-only `SELECT` AST checks (`422` on DDL/DML/syntax error).

- **`GET /api/v1/saved-queries`**: Paginated workspace search (`search`, `page`, `page_size`).
- **`POST /api/v1/saved-queries`**: Validate SQL, compute SHA-256 `sql_fingerprint`, and persist reusable query (`201 Created`).
- **`GET /api/v1/saved-queries/{id}`**: Fetch single saved query (`200 OK` / `403` / `404`).
- **`PATCH /api/v1/saved-queries/{id}`**: Partial update (`title`, `description`, `sql_text`, `connection_id`, `tags`), recomputing fingerprint when SQL changes (`200 OK` / `403` / `404` / `422`).
- **`DELETE /api/v1/saved-queries/{id}`**: Remove saved query (`204 No Content` / `403` / `404`).

---

### Benchmarks

Compare before/after query plans and performance deltas without executing DDL or auto-applying suggested indexes.

- **`POST /api/v1/benchmarks`**: Requires `member`+ role and heavy-operation rate limit. Accepts either (`baseline_query_run_id`, `optimized_query_run_id`) or (`baseline_sql`, `optimized_sql`) plus `name`, `optimization_label`, `notes`, and `execution_mode` (`"explain"` default, `"explain_analyze"` permitted ONLY on approved demo targets where `allow_explain_analyze=True`; otherwise `403 Forbidden`). Returns `201 Created` with `baseline_metrics`, `optimized_metrics`, and `delta_summary` keeping planner cost distinct from measured runtime (`metric_basis: "planner_estimate" | "measured_runtime"`).
- **`GET /api/v1/benchmarks`**: Paginated workspace benchmark comparisons (`viewer`+, cached with generation invalidation).
- **`GET /api/v1/benchmarks/{id}`**: Fetch a single benchmark comparison (`viewer`+, `200 OK` / `403` / `404`).

---

## Global Security Responses & Limits

- **`401 Unauthorized`**: Missing, expired, revoked, wrong-`iss`/`aud`, or invalidly signed Bearer JWT (or refresh token reuse).
- **`403 Forbidden`**: Authenticated caller lacks workspace membership or required RBAC role permission.
- **`413 Payload Too Large`**: Request exceeds `MAX_REQUEST_BODY_BYTES` (default 1 MiB).
- **`429 Too Many Requests`**: Rate limit exceeded; response includes `Retry-After` and `X-RateLimit-*` headers.

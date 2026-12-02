# QueryLens Security Architecture

## Threat Model

Accepting arbitrary SQL from users and inspecting databases carries high security risk:

- **Arbitrary SQL execution / data mutation**: Submitting `DROP`, `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `COPY`, `ALTER`, or multi-statement SQL (`SELECT 1; DROP TABLE ...`).
- **Side effects inside `EXPLAIN ANALYZE`**: Unlike `EXPLAIN`, `EXPLAIN (ANALYZE)` actually executes the query plan. A read-only transaction (`SET TRANSACTION READ ONLY`) does not prevent side-effecting volatile functions, advisory locks, `pg_sleep()`, or resource-exhausting cross joins.
- **Control-plane compromise**: If queries ran against the application database, users could read credentials, query histories, or other workspaces' plans.
- **Server-Side Request Forgery (SSRF)**: Allowing arbitrary hostnames/IPs in connection forms could let attackers probe internal cloud metadata services or internal network ports.
- **Credential leakage**: Storing plaintext DB passwords or returning passwords in API responses / logs.

---

## Defense-in-Depth Controls

### 1. Control-Plane vs. Target-Plane Separation
- `querylens_app` (Application DB) and `querylens_demo` (Target DB) run with separate credentials, schemas, and connection pools.
- The analysis worker never opens a target-query session against `querylens_app`.

### 2. Connection Allowlist (Anti-SSRF)
- Target connections are checked against an explicit host/port allowlist (`ALLOWED_TARGET_HOSTS`, defaulting to `demo-postgres` / `localhost` in local development).
- Arbitrary external database URLs are rejected during connection creation and before worker execution.

### 3. PostgreSQL AST Validation (`pglast`)
- All submitted SQL is parsed using PostgreSQL's native parser (`pglast` / `libpg_query`) rather than regex matching.
- **Single-statement enforcement**: Rejects multi-statement payloads (`len(parsed_stmts) != 1`).
- **Read-only AST whitelist**: Only `SelectStmt` nodes (including CTEs/subqueries composed of `SelectStmt`) are permitted. DDL, DML, `CALL`, `DO`, `COPY`, `SET`, `EXPLAIN`, and transaction-control statements are rejected.
- **Dangerous function & catalog checks**: Phase 2/3 validation rejects disallowed administrative or sleep/network-inducing functions (e.g., `pg_sleep`, `dblink`, `lo_import`, `pg_read_file`).

### 4. Restricted `EXPLAIN ANALYZE` & Controlled Benchmarking
- Planner-only `EXPLAIN (SUMMARY, FORMAT JSON)` is the mandatory default across query analysis and `/api/v1/benchmarks`.
- `EXPLAIN (ANALYZE, BUFFERS, SUMMARY, FORMAT JSON)` is restricted strictly to connections marked `is_demo=True` AND `allow_explain_analyze=True` (rejected with `403 Forbidden` otherwise).
- QueryLens never executes recommended DDL (`CREATE INDEX` or `DROP INDEX`) automatically and labels planner cost comparisons distinctly from measured execution times.

### 5. Least-Privilege Read-Only Target Role
- The controlled demo database creates a dedicated `querylens_readonly` role granted `CONNECT`, `USAGE` on `public`, and `SELECT` on demo tables only—never `SUPERUSER`, `CREATEDB`, `CREATEROLE`, or write privileges.
- Each analysis or benchmark session executes inside:
  - `BEGIN READ ONLY`
  - `SET LOCAL statement_timeout = '5000ms'`
  - `SET LOCAL lock_timeout = '1000ms'`
  - `SET LOCAL idle_in_transaction_session_timeout = '10000ms'`

### 6. Credential Encryption, Cache Safety & Redaction
- Target database passwords are encrypted with `cryptography.fernet.Fernet` using a configurable `CREDENTIAL_ENCRYPTION_KEY` environment variable (never hardcoded in source control).
- API response schemas strictly exclude `encrypted_password`, DB credentials, and sensitive target host details on history/autocomplete responses.
- Two-tier cache keys (`ql:v1:ws:{workspace_id}:...`) never store connection secrets and validate embedded `workspace_id` on read.
- `SQLAutocompleteTrie` rejects database objects lacking an explicit `workspace_id` and filters unauthorized workspaces.
- Structured logging redacts literals from normalized SQL and omits connection secrets.

### 7. Workspace Isolation & Non-Superuser Row-Level Security
- Every workspace-scoped API (connections, job status, plans, recommendations, history, autocomplete, saved queries, benchmarks) requires Bearer JWT auth, verifies `workspace_members` RBAC membership (`owner`/`admin`/`member`/`viewer`), and rejects cross-workspace requests with `403 Forbidden`.
- **Application DB (`querylens_app`) Isolation**: Runtime FastAPI and Celery worker database engines connect exclusively through the restricted `querylens_runtime` PostgreSQL role (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT`), keeping Alembic schema migrations separate on the table-owner `querylens` role (`backend/alembic/env.py`).
- **Transaction-Local RLS Scoping**: `backend/app/core/database.py` registers a SQLAlchemy `after_begin` hook and explicit `set_async_workspace_context` / `set_sync_workspace_context` helpers calling `SELECT set_config('app.current_workspace_id', :ws_id, true)` (`is_local = true`). All 6 workspace-owned tables (`db_connections`, `query_runs`, `query_plans`, `recommendations`, `saved_queries`, `benchmark_runs`) enforce `workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid`. Using `is_local = true` resets the setting cleanly at transaction commit/rollback so connection pooling cannot leak workspace state across requests, and Celery workers reject jobs with missing or mismatched `workspace_id`.

### 8. Authentication, Session Rotation & Workspace RBAC (Phase 5)
- **Password Hashing & Policy**: Passwords require 10–128 characters containing uppercase, lowercase, digit, and special characters without whitespace or email substrings, hashed via Argon2id (`pwdlib.PasswordHash.recommended()`). Unknown-email logins execute constant-time dummy Argon2id verification to avoid account enumeration.
- **Strict JWT Access Tokens**: Short-lived JWTs (`HS256`/`HS384`/`HS512` whitelist via `PyJWT`) require environment-managed >=32-byte `JWT_SECRET_KEY` secrets (no hardcoded fallbacks) and strictly validate signature, `exp`, `iat`, `sub`, `iss`, `aud`, `jti`, token `type == "access"`, and active session family (`fid`). Unsigned `alg=none` and algorithm confusion tokens are rejected with `401`.
- **Rotating Refresh Tokens & Reuse Detection**: 384-bit opaque refresh tokens are stored only as SHA-256 digests (`refresh_tokens.token_hash`), transmitted in `HttpOnly`, `SameSite=Lax`, `/api/v1/auth`-scoped cookies (paired with memory-only access tokens on the frontend). Refresh rotation locks rows `FOR UPDATE`; presenting an already rotated or revoked token immediately revokes the entire `family_id` (`refresh_token_reuse_detected`), invalidating both active refresh tokens and access tokens bound to that session family. Logout revokes the full session family immediately.
- **RBAC & Anti-Escalation (`backend/app/core/rbac.py`)**: Every protected route requires Bearer JWT auth and verifies real membership in `workspace_members` (never trusting unverified `X-Workspace-Id` headers). Roles are `owner`, `admin`, `member`, and `viewer`:
  - `viewer`: read-only access + SQL syntax validation; blocked from query analysis, saved-query writes, benchmarks creation, workspace updates, and member administration (`403 Forbidden`).
  - `admin`: can manage non-owner members and rename workspaces; blocked from deleting workspaces, promoting to `owner`, or modifying/removing `owner` seats (`403`).
  - Last-owner safeguard prevents demoting or removing the sole remaining `owner` (`400 Bad Request`).

### 9. API Rate Limiting, Body Caps, CORS & Log Redaction
- **Atomic Redis Lua Rate Limiter (`rate_limit_service.py`)**: Sliding-window sorted-set (`ZREMRANGEBYSCORE` / `ZCARD` / `ZADD`) executed atomically in Redis Lua per client IP (auth endpoints) or verified JWT `sub` (standard API and heavy `/queries/analyze` & `/benchmarks` endpoints), returning `429 Too Many Requests` with `Retry-After` and `X-RateLimit-*` headers. `X-Forwarded-For` is ignored unless the peer IP matches configured `TRUSTED_PROXY_IPS`.
- **Failure Policy**: Configurable via `RATE_LIMIT_FAIL_OPEN` (default `true` for graceful degradation if Redis is momentarily unreachable in dev/test) and `RATE_LIMIT_AUTH_FAIL_CLOSED` (returns `503 Service Unavailable` on auth endpoints during Redis outages when set `true`).
- **HTTP Hardening (`middleware/security.py`, `main.py`, `core/logging.py`)**: Pure-ASGI `RequestSizeLimitMiddleware` enforces `MAX_REQUEST_BODY_BYTES` (default 1 MiB) on both `Content-Length` headers and chunked request streams (`413 Payload Too Large`); CORS restricts origins, methods (`GET, POST, PATCH, DELETE, OPTIONS`), and headers explicitly; responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, and `Cache-Control: no-store` / `Content-Security-Policy` on `/api/*`; `JsonLogFormatter` scrubs Bearer tokens, secrets, passwords, and PostgreSQL DSN credentials from logs and tracebacks.

### Deployment Hardening Notes
- When deploying behind HTTPS TLS termination, set `COOKIE_SECURE=true`, configure `TRUSTED_PROXY_IPS` to your reverse proxy IPs, rotate strong 256-bit `JWT_SECRET_KEY` and Fernet `CREDENTIAL_ENCRYPTION_KEY` values, and optionally enable `RATE_LIMIT_AUTH_FAIL_CLOSED=true`.

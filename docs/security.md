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

### 7. Workspace Isolation & Row-Level Security
- Every workspace-scoped API (job status, plans, recommendations, history, autocomplete, saved queries, benchmarks) checks active workspace ownership and returns `403 Forbidden` on cross-workspace access.
- Application DB tables implement PostgreSQL Row-Level Security (`ENABLE ROW LEVEL SECURITY`) scoped by `app.current_workspace_id` as an additional defense layer.

### Known Security Limitations (Pre-Phase 5)
- Full JWT user authentication and RBAC login flows (`/auth/*`) remain scoped for Phase 5; in the single-tenant developer environment, `X-Workspace-Id` defaults to the demo workspace when omitted, so production multi-tenant deployment must enable JWT authentication (`Phase 5`) before internet exposure.
- Redis API rate limiting middleware is scheduled for Phase 5 alongside user authentication.

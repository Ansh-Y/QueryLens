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

### 4. Restricted `EXPLAIN ANALYZE`
- `EXPLAIN (FORMAT JSON)` runs only PostgreSQL's planner without executing query operators.
- `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` is restricted strictly to connections marked `is_demo=True` AND `allow_explain_analyze=True`.

### 5. Least-Privilege Read-Only Target Role
- The controlled demo database creates a dedicated `querylens_readonly` role granted `CONNECT`, `USAGE` on `public`, and `SELECT` on demo tables only—never `SUPERUSER`, `CREATEDB`, `CREATEROLE`, or write privileges.
- Each analysis session executes inside:
  - `BEGIN READ ONLY`
  - `SET LOCAL statement_timeout = '5000ms'`
  - `SET LOCAL lock_timeout = '1000ms'`
  - `SET LOCAL idle_in_transaction_session_timeout = '10000ms'`

### 6. Credential Encryption & Redaction
- Target database passwords are encrypted with `cryptography.fernet.Fernet` using a configurable `CREDENTIAL_ENCRYPTION_KEY` environment variable (never hardcoded in source control).
- API response schemas strictly exclude `encrypted_password` and decrypted secrets.
- Structured logging redacts literals from normalized SQL and omits connection secrets.

### 7. Workspace Isolation & Row-Level Security
- Every workspace-scoped API checks membership in `workspace_members`.
- Application DB tables implement PostgreSQL Row-Level Security (`ENABLE ROW LEVEL SECURITY`) scoped by `app.current_workspace_id` as an additional defense layer.

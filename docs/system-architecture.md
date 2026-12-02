# QueryLens System Architecture

QueryLens separates the **Control Plane** (auth, workspaces, saved queries, query runs, parsed plans, recommendations, benchmarks) from the **Controlled Data Plane** (`querylens_demo`, accessed exclusively over read-only PostgreSQL roles with strict SQL AST validation and execution timeouts).

---

## 1. Overall System Architecture

```mermaid
flowchart LR
    User["Developer Browser (React 19 + Monaco + React Flow)"]
    Proxy["Nginx Reverse Proxy / CDN"]
    API["FastAPI Backend (ASGI + PyJWT + RBAC + Rate Limit)"]
    Redis[("Redis 7 (Rate Limit Lua + L2 Cache + Celery Broker)")]
    Worker["Celery Worker (pglast AST + Analyzer + R1-R10 Engine)"]
    AppDB[("PostgreSQL 16 Control Plane (querylens_app + RLS)")]
    DemoDB[("PostgreSQL 16 Data Plane (querylens_demo, read-only)")]

    User -->|"HTTPS / REST JSON + HttpOnly Cookie"| Proxy
    Proxy -->|"/api/* & /health"| API
    API <-->|"Sliding-Window Lua + L2 Cache"| Redis
    API <-->|"AsyncPG/Psycopg (querylens_runtime + SET LOCAL RLS)"| AppDB
    API -->|"Enqueue query_run_id + workspace_id"| Redis
    Redis -->|"BRPOP Task"| Worker
    Worker -->|"EXPLAIN (SUMMARY, FORMAT JSON)"| DemoDB
    Worker -->|"Persist Plans, Recs & Worker Metrics"| AppDB
```

---

## 2. SQL Analysis Workflow

```mermaid
flowchart TD
    Input["SQL Input (Monaco Editor)"] --> Parse["pglast AST Parser (validate_sql)"]
    Parse -->|"DDL / DML / Multi-Stmt / Unsafe Func"| Reject["422 Structured AST Validation Error"]
    Parse -->|"Valid Single Read-Only SELECT / CTE"| FP["AST Literal Normalization + SHA-256 Fingerprint"]
    FP --> CreateRun["Persist QueryRun (status=pending, RLS-bound)"]
    CreateRun --> Queue["Dispatch analyze_query_task(run_id, workspace_id)"]
    Queue --> Explain["Worker: Connect as querylens_readonly + READ ONLY + timeouts"]
    Explain --> PlanParse["Parse EXPLAIN JSON -> Tree, Subtree Cost & Hotspot Scores"]
    PlanParse --> Rules["Run Deterministic Rules R1-R10 + Deduplicate"]
    Rules --> Save["Persist QueryPlan + Recommendations -> status=completed"]
    Save --> Invalidate["Invalidate L1 LRU + L2 Redis Caches"]
    Invalidate --> UI["Frontend Polls -> React Flow Tree + Rule Evidence"]
```

---

## 3. Authentication & Refresh-Token Flow

```mermaid
sequenceDiagram
    participant Browser as "React SPA (Memory Token Only)"
    participant API as "FastAPI /api/v1/auth"
    participant DB as "PostgreSQL (users & refresh_tokens)"

    Browser->>API: "POST /auth/login (email, password)"
    API->>DB: "Lookup user + Constant-Time Argon2id Verify"
    DB-->>API: "User + Workspace Memberships"
    API->>DB: "Insert SHA-256 Refresh Token Hash (family_id)"
    API-->>Browser: "200 Access JWT (in memory) + Set-Cookie: ql_refresh_token (HttpOnly)"

    Browser->>API: "GET /queries/history (Authorization: Bearer JWT)"
    Note over Browser,API: "If 401 (Expired JWT) -> Single-Flight Silent Refresh"
    Browser->>API: "POST /auth/refresh (Cookie: ql_refresh_token)"
    API->>DB: "SELECT FOR UPDATE refresh_tokens WHERE token_hash = sha256"
    alt "Token Valid & Unrevoked"
        API->>DB: "Revoke Old Token (replaced_by_token_id) & Issue Child Hash"
        API-->>Browser: "200 New Access JWT + Rotated HttpOnly Cookie"
    else "Reused / Previously Rotated Token"
        API->>DB: "Revoke ENTIRE token family_id (refresh_token_reuse_detected)"
        API-->>Browser: "401 Unauthorized + Clear Cookie"
    end
```

---

## 4. Workspace Authorization & PostgreSQL RLS

```mermaid
flowchart TD
    Req["Incoming Request (Bearer JWT + X-Workspace-Id)"] --> AuthDep["get_current_user: Verify JWT Signature, iss, aud, exp, Active Family"]
    AuthDep -->|"Invalid / Revoked"| Deny401["401 Unauthorized"]
    AuthDep -->|"Valid User"| WSDep["require_header_workspace_role(Permission)"]
    WSDep --> DBCheck["Query workspaces & workspace_members (user_id, workspace_id)"]
    DBCheck -->|"Workspace Not Found"| Deny404["404 Not Found"]
    DBCheck -->|"Not a Member"| Deny403["403 Forbidden (X-Workspace-Id Spoof Blocked)"]
    DBCheck -->|"Role Lacks Permission"| DenyRBAC["403 Forbidden (RBAC Matrix)"]
    DBCheck -->|"Authorized (owner / admin / member / viewer)"| BindRLS["SET LOCAL app.current_workspace_id = workspace_id"]
    BindRLS --> ExecQuery["Execute SQL via querylens_runtime (NOSUPERUSER, NOINHERIT)"]
    ExecQuery --> PGPolicy["PostgreSQL RLS Policy Checks current_setting('app.current_workspace_id')"]
```

---

## 5. Celery Asynchronous Execution Architecture

```mermaid
sequenceDiagram
    participant API as "FastAPI API"
    participant Broker as "Redis Broker (DB 0)"
    participant Worker as "Celery Worker (acks_late=true)"
    participant AppDB as "querylens_app (querylens_runtime)"
    participant DemoDB as "querylens_demo (querylens_readonly)"

    API->>AppDB: "Insert QueryRun (status=pending)"
    API->>Broker: "delay(query_run_id, workspace_id)"
    API-->>API: "Return 202 Accepted (job_id)"
    Broker->>Worker: "Deliver Task (prefetch_multiplier=1)"
    Worker->>AppDB: "SET LOCAL app.current_workspace_id -> status=running"
    Worker->>DemoDB: "BEGIN; SET LOCAL TRANSACTION READ ONLY; statement_timeout=5000ms; EXPLAIN (SUMMARY, FORMAT JSON)"
    DemoDB-->>Worker: "Raw EXPLAIN JSON + pg_class/pg_indexes Metadata"
    Worker->>AppDB: "Persist QueryPlan + R1-R10 Recommendations -> status=completed"
    Worker->>Broker: "Invalidate Cache Keys & Increment ql:v1:metrics:worker"
    Worker-->>Broker: "ACK Task"
```

---

## 6. Two-Tier Redis Caching Architecture

```mermaid
flowchart LR
    Read["Read Request (Plan / Recs / History / Saved / Benchmarks)"] --> L1{"Tier 1: In-Process LRU Cache (O(1) Hash Map + DLL)"}
    L1 -->|"Hit & Unexpired"| ReturnFast["Return Cached Payload"]
    L1 -->|"Miss"| L2{"Tier 2: Redis L2 Cache (ql:v1:ws:{ws_id}:...)"}
    L2 -->|"Hit & Workspace ID Verified"| PopulateL1["Backfill L1 LRU (Bounded TTL) -> Return"]
    L2 -->|"Miss or Redis Offline (Fail-Soft)"| PG["Query PostgreSQL (RLS-Scoped)"]
    PG --> WriteBack["Store in L1 + Redis EX TTL (Versioned by Namespace Gen Token)"]
    Mutation["Write Event (Analyze Complete / Save / Delete / Benchmark)"] --> Inv["Delete Explicit Keys + INCR Workspace Generation Key + Evict L1 Prefix"]
```

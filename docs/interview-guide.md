# QueryLens Engineering & System Design Interview Guide

A comprehensive technical walkthrough of every architectural decision, database internal, algorithm, distributed systems trade-off, and security defense in **QueryLens**.

---

## 1. Why QueryLens Was Built

- **Simple explanation**: Developers often see "query X is slow" in production without knowing *why* PostgreSQL chose a sequential scan, why a sort spilled, or why changing a literal produces an identical structural plan. QueryLens parses SQL safely, runs `EXPLAIN (FORMAT JSON)` asynchronously, visualizes execution trees, and produces deterministic evidence-backed optimization advice.
- **Why it was selected**: Raw `EXPLAIN ANALYZE` text dumps are hard for application engineers to read under pressure, while AI SQL rewriters frequently hallucinate indexes without reading table row statistics or existing index definitions.
- **How it works in QueryLens**: Separates a multi-tenant control plane (`querylens_app`) from an isolated read-only target database (`querylens_demo`), parses ASTs via `pglast`, scores execution plans with O(V) post-order traversal, and evaluates rules `R1`–`R10` deterministically.
- **Alternative approaches**: Rely solely on `pg_stat_statements` aggregates, ad-hoc DBA `psql` scripts, or LLM-only prompt wrappers.
- **Trade-offs**: Deterministic rules never "magically invent" speculative rewrites across exotic SQL Dialects, preferring conservative, auditable evidence over unconstrained LLM guesses.
- **Potential interviewer follow-up questions**:
  - *How is QueryLens different from `pg_stat_statements`?* (`pg_stat_statements` gives historical averages/totals but does not visualize plan trees, diagnose individual index suitability against `pg_indexes`, or run interactive before/after comparisons.)
  - *Why not auto-apply `CREATE INDEX` directly?* (Adding indexes writes locks/metadata and increases INSERT/UPDATE write amplification; benchmarks must prove planner improvement before human migration review.)

---

## 2. System Architecture

- **Simple explanation**: A decoupled three-tier architecture: React SPA UI -> FastAPI async API -> PostgreSQL Control Plane + Redis + Celery Worker -> Controlled PostgreSQL Data Plane.
- **Why it was selected**: `EXPLAIN` execution can block for seconds on complex plans; isolating slow planner/target I/O inside Celery workers prevents exhausting FastAPI HTTP worker loops and enables horizontal scaling.
- **How it works in QueryLens**: API handles auth, RBAC, rate limits, cache reads, and job submission (`202 Accepted`); Celery consumes tasks from Redis DB `0`, inspects `querylens_demo` via `querylens_readonly`, and persists plans/recommendations into `querylens_app` under `querylens_runtime` RLS context (`SET LOCAL app.current_workspace_id`). See [System Architecture Diagrams](system-architecture.md).
- **Alternative approaches**: Monolithic synchronous REST endpoints running `psycopg` calls inline on the web server thread, or serverless stateless functions without background brokers.
- **Trade-offs**: Adds Celery + Redis operational components and eventual consistency (`pending` -> `running` -> `completed` polling) in exchange for bounded tail latency (`8.41 ms` p95 HTTP API response) and crash resilience (`task_acks_late=True`).
- **Potential interviewer follow-up questions**:
  - *How would you switch from polling (`/queries/jobs/{id}`) to push updates?* (Add Redis Pub/Sub -> FastAPI SSE/WebSockets keyed by authenticated workspace membership.)
  - *How does the control plane avoid leaking tenant rows between connections?* (Every DB transaction binds `SET LOCAL app.current_workspace_id` on a `NOSUPERUSER` role.)

---

## 3. Why FastAPI and React

- **Simple explanation**: FastAPI provides typed Python async APIs that sit in the same ecosystem as PostgreSQL `pglast` bindings and Celery; React + TypeScript provides component state, Monaco code editing, React Flow interactive execution trees, and Recharts visualizations.
- **Why it was selected**: `pglast` (`libpg_query` C extension) runs natively in Python, making FastAPI + Pydantic v2 share data models seamlessly across API validation, Celery workers, and the `analyzer` package without cross-language IPC overhead. On the UI side, `@xyflow/react` and `@monaco-editor/react` give IDE-grade interactivity.
- **How it works in QueryLens**: Pydantic v2 validates API contracts cleanly; lazy route code-splitting (`vite.config.ts`) keeps main initial JS entry at `~102 kB` (`33 kB` gzip) while loading `vendor-monaco`, `vendor-reactflow`, and `vendor-recharts` on demand.
- **Alternative approaches**: Go API calling a separate C/Python AST microservice over gRPC, or Next.js SSR.
- **Trade-offs**: Python GIL limits CPU-bound concurrency per worker process (mitigated by multi-worker Uvicorn + multi-process Celery concurrency and low sub-millisecond `pglast`/rule execution); pure client SPA simplifies Nginx/Vercel deployment at the cost of no server-rendered HTML SEO (unnecessary behind auth).
- **Potential interviewer follow-up questions**:
  - *Why didn't Monaco Editor bloat your initial bundle?* (Lazy-loaded route chunks plus `rolldownOptions.codeSplitting` isolate `@monaco-editor` and `recharts` into separate cacheable chunks.)

---

## 4. PostgreSQL EXPLAIN JSON

- **Simple explanation**: PostgreSQL's `EXPLAIN (FORMAT JSON)` outputs the exact physical query operator tree (`Seq Scan`, `Index Scan`, `Nested Loop`, `Hash Join`, `Sort`, `Limit`) with startup/total costs, estimated rows, widths, and optional actual runtime/buffer counts when `ANALYZE` is enabled.
- **Why it was selected**: Text `EXPLAIN` requires fragile string indentation parsing and omits hierarchical keys; JSON output preserves unambiguous nesting (`Plans[]`), filter expressions, sort keys, join types, and planning timings.
- **How it works in QueryLens**: Workers default strictly to `EXPLAIN (SUMMARY, FORMAT JSON)` (`plan_parser.py`) inside a read-only transaction (`SET LOCAL TRANSACTION READ ONLY`, `statement_timeout = 5000ms`), normalizing trees into positional React Flow nodes and calculating exclusive vs. inclusive subtree cost (`compute_subtree_metrics`).
- **Alternative approaches**: Parsing raw text `EXPLAIN`, inspecting `auto_explain` logs offline, or parsing XML output.
- **Trade-offs**: Planner-only `EXPLAIN` cannot measure real buffer hits or runtime skew (so rules `R3` and `R5` explicitly report `"insufficient evidence"` rather than guessing!), protecting target DBs from executing slow queries blindly unless `allow_explain_analyze` is explicitly authorized on a demo database.
- **Potential interviewer follow-up questions**:
  - *What is the difference between Startup Cost, Total Cost, and Exclusive Cost?* (Startup is cost before first tuple, Total includes child subtrees; Exclusive Cost = `node.Total - sum(child.Total)`, isolating how much work the operator itself adds.)

---

## 5. SQL AST Parsing

- **Simple explanation**: An Abstract Syntax Tree (AST) breaks SQL into its exact grammatical structure (select targets, `FROM` tables, `WHERE` predicates, subqueries, CTEs) using PostgreSQL's actual C parser (`libpg_query` via `pglast`), rather than fragile regular expressions.
- **Why it was selected**: Regex filters are trivially bypassed with nested comments (`/*SELECT*/`), PostgreSQL dollar-quoting (`$$...$$`), CTEs containing `DELETE`/`UPDATE`, or multi-statement injection (`; DROP TABLE`).
- **How it works in QueryLens**: `analyzer/parser/sql_parser.py` parses input with `pglast.parse_sql()`, verifies `len(tree.stmts) == 1`, walks every AST node rejecting writeable CTEs (`InsertStmt`/`UpdateStmt`/`DeleteStmt`), `SelectStmt` locking clauses (`ForUpdate`), and dangerous `FuncCall`s (like `pg_terminate_backend` or `pg_sleep`), and extracts tables/columns/wildcards (`ast_extractor.py`).
- **Alternative approaches**: Regex blocklists or pure `sqlparse` heuristics.
- **Trade-offs**: Slightly heavier dependency (`pglast` wraps C code, ~`0.7 ms` per query parse) and PostgreSQL-specific grammar—in exchange for parser parity with PostgreSQL itself.
- **Potential interviewer follow-up questions**:
  - *Why isn't `sqlparse` sufficient for security validation?* (`sqlparse` is a non-validating tokenizer; `pglast` runs PostgreSQL's actual grammar and fails safely on invalid or ambiguous syntax.)

---

## 6. SQL Fingerprinting

- **Simple explanation**: Fingerprinting converts queries like `WHERE id = 42` and `WHERE id = 999` into the same canonical hash so metrics aggregate by query shape instead of exploding per literal value.
- **Why it was selected**: Tracking slow-query frequency (`R6`, `TopKSlowQueries`) or cacheable patterns requires grouping parameterized query templates accurately.
- **How it works in QueryLens**: `analyzer/parser/fingerprint.py` walks the `pglast` AST, replaces literal `A_Const` strings/numbers/booleans/NULLs and collapses normalized constant `IN (...)` lists, preserves structural differences (`INNER JOIN` vs `LEFT JOIN`, `IS NULL` vs `IS NOT NULL`, `SELECT *` vs explicit columns, sort directions), and computes SHA-256 (`~0.73 ms`/query).
- **Alternative approaches**: Regex number/quote stripping or reading `pg_stat_statements.queryid` post-execution.
- **Trade-offs**: Custom AST walking works *before* running a query against a DB and remains deterministic across PostgreSQL minor versions, whereas naive regex stripping conflates column aliases (`t1`/`t2`) or string tokens inside identifiers.
- **Potential interviewer follow-up questions**:
  - *Why collapse `IN (1, 2)` and `IN (1, 2, 3)`?* (ORM `WHERE id IN (...)` filters vary batch size across calls while representing the same logical query shape for slow-pattern aggregation.)

---

## 7. R1–R10 Recommendation Logic

- **Simple explanation**: Ten deterministic, rule-based analyzers (`analyzer/optimizer/rules/`) inspect BOTH the PostgreSQL AST metadata AND the physical `EXPLAIN` plan + `pg_class`/`pg_indexes` catalog data to flag verifiable performance bottlenecks.
- **Why it was selected**: Every finding must explain *what* triggered it (e.g., exact `node_ids`, `cost_share_pct`, `estimated_rows`, predicate columns), state concrete optimization actions, and surface trade-offs.
- **How it works in QueryLens**: Rules implement a uniform interface evaluating `(plan, ast_metadata, table_stats, index_metadata, fingerprint_stats)` and emit either findings + diagnostics (`triggered`, `passed`, or `insufficient evidence`) prioritized by severity and confidence (`scoring.py`, deduplicated cleanly).
- **Alternative approaches**: Unconstrained LLM prompting or threshold-only rules ignoring catalog indexes.
- **Trade-offs**: Avoids hallucination and runs in `~0.02 ms`/plan, though nuanced rewrite equivalence (e.g., complex window functions) stays conservative rather than rewriting arbitrary SQL automatically.
- **Potential interviewer follow-up questions**:
  - *How does `R7` avoid false positives on `COUNT(*)`?* (`ast_extractor.py` distinguishes top-level `A_Star` target projections vs. `FuncCall(agg_star=True)` and `EXISTS` sublinks.)
  - *How does `R8` handle PostgreSQL automatic subquery decorrelation?* (Checks both AST outer-column references AND whether the planner actually kept a `SubPlan`/correlated `Filter`/`Index Cond` rather than flattening to a `Hash Join` / `Semi Join`.)

---

## 8. LRU Cache

- **Simple explanation**: A fixed-capacity cache evicting the Least Recently Used item in O(1) constant time so hot query plans/recommendations stay fast without unbounded RAM growth.
- **Why it was selected**: In-process L1 caching eliminates Redis round-trips for hot read endpoints (`plan`, `recommendations`) while capping memory strictly under container limits (`512 MiB` backend).
- **How it works in QueryLens**: `analyzer/algorithms/lru_cache.py` pairs a Python dict (`key -> Node`) with a custom doubly linked list (`_head` / `_tail` sentinels) tracking access order in O(1) `get`, `put`, and `delete`, plus per-entry monotonic TTL expiration (`4.32x` faster than `list.remove`-based baseline across 20k ops).
- **Alternative approaches**: Unbounded dict (memory leak) or `functools.lru_cache` (lacks per-key prefix eviction and explicit TTL tracking).
- **Trade-offs**: In-process cache is per-worker (`2` Uvicorn workers don't share RAM); Redis L2 cache + namespace generation tokens reconcile freshness across workers.
- **Potential interviewer follow-up questions**:
  - *Why combine a Hash Map AND a Doubly Linked List?* (Hash map gives O(1) node lookup; doubly linked list gives O(1) node promotion and tail eviction without shifting array elements.)

---

## 9. Min Heap and Top-K

- **Simple explanation**: Maintains the top `K` slowest query fingerprints streaming in without sorting the entire query history repeatedly.
- **Why it was selected**: Sorting `N` distinct query fingerprints on every dashboard/history read costs O(N log N); keeping a size-`K` min heap keeps updates at O(log K) regardless of history volume.
- **How it works in QueryLens**: `analyzer/algorithms/priority_queue.py` + `top_k.py` implement an `IndexedMinHeap` (binary heap array + `index_by_key` hash map supporting O(log K) updates for existing keys and O(K log K) extraction), benchmarking **`3.13x` faster** than dict + full sorting across 50k events.
- **Alternative approaches**: PostgreSQL `ORDER BY total_cost DESC LIMIT K` on every request or Python `heapq.nlargest` over the full dataset.
- **Trade-offs**: Heap tracks workspace-scoped aggregates accurately in memory (`O(K)` space), complementing persisted DB queries for full paginated history.
- **Potential interviewer follow-up questions**:
  - *Why use an Indexed Min Heap instead of standard `heapq`?* (Updating the running average cost of an *existing* fingerprint inside standard `heapq` requires O(K) linear scan or stale tombstones; an index map gives direct O(log K) sift-up/down in place.)

---

## 10. Trie Autocomplete

- **Simple explanation**: A prefix tree storing SQL schema identifiers (`orders`, `orders.customer_id`) keyed per workspace for instant O(L) prefix completions (where `L` is typed prefix length).
- **Why it was selected**: SQL workspace editors expect responsive table/column completions without scanning thousands of cached schema entries linearly on every keystroke.
- **How it works in QueryLens**: `analyzer/algorithms/trie.py` builds workspace-partitioned `SQLAutocompleteTrie` structures populated safely from allowlisted target `information_schema` inspection (`autocomplete_service.py`), benchmarking **`6.44x` faster** than linear prefix filtering across 5,000 schema entries.
- **Alternative approaches**: Database `ILIKE 'prefix%'` queries per keystroke or naive Python `startswith` loops.
- **Trade-offs**: Higher memory per character vs. sorted list binary search, justified by tiny schema symbol counts (`<10k` tables/columns per tenant) and workspace isolation.
- **Potential interviewer follow-up questions**:
  - *How do you prevent Workspace A's table names from leaking into Workspace B's autocomplete?* (`SQLAutocompleteTrie` stores completely separate root tries keyed by `workspace_id`.)

---

## 11. Sliding-Window Latency Detection

- **Simple explanation**: Tracks recent execution times over a rolling window and raises anomaly alerts when new queries deviate sharply from rolling median / mean baselines.
- **Why it was selected**: Sudden data skew or dropped indexes manifest as latency spikes before global averages move appreciably.
- **How it works in QueryLens**: `analyzer/algorithms/sliding_window.py` uses bounded per-workspace circular windows (`collections.deque`) calculating both Z-score (when `N` is sufficient) and robust Median Absolute Deviation (MAD) so extreme historical spikes don't mask subsequent anomalies, handling cold-start safely.
- **Alternative approaches**: Fixed static thresholds (`> 500ms`) or external time-series alerting systems (Prometheus/Datadog).
- **Trade-offs**: Works self-contained in-app for fast query-history diagnostics without requiring external APM licensing, while losing historical state on process restart (DB retains full run timestamps).
- **Potential interviewer follow-up questions**:
  - *Why compute MAD in addition to standard deviation / Z-score?* (A single massive outlier inflates sample standard deviation enough to hide subsequent medium spikes; MAD relies on medians and stays robust.)

---

## 12. Redis Caching and Invalidation

- **Simple explanation**: Two-tier caching (`L1` local LRU -> `L2` shared Redis) paired with atomic workspace version numbers (`generation tokens`) so list pages never serve stale data after writes.
- **Why it was selected**: Paginated endpoints (`/queries/history`, `/saved-queries`, `/benchmarks`) depend on limit/offset/filter parameters—invalidating every filter permutation via Redis `KEYS *` scans blocks Redis in production!
- **How it works in QueryLens**: `backend/app/services/cache_service.py` keys paginated entries with `ql:v1:ws:{ws_id}:{ns}:g{gen}:{params_hash}`. On writes (Celery task completion, saved query update, benchmark creation), QueryLens deletes direct item keys (`plan`, `recs`) and performs an O(1) `INCR` on the namespace generation key while purging matching L1 prefixes—and degrades gracefully to L1/Postgres if Redis disconnects.
- **Alternative approaches**: Short 5-second TTLs only (causes lag after user saves) or `SCAN` + `DEL` loops.
- **Trade-offs**: Multi-worker L1 list entries rely on bounded short TTL (`min(ttl, 60s)`) when invalidated by another process until Redis generation mismatch triggers immediate miss on next read; zero blocking `KEYS *` commands ever run.
- **Potential interviewer follow-up questions**:
  - *What happens if Redis crashes temporarily during read traffic?* (`CacheService` catches `RedisError`, increments `redis_errors`, and falls back cleanly to L1 + PostgreSQL without returning 500s.)

---

## 13. Celery and Asynchronous Execution

- **Simple explanation**: FastAPI offloads SQL analysis onto a separate Celery worker queue backed by Redis, returning a trackable `job_id` immediately.
- **Why it was selected**: Running target DB `EXPLAIN` and catalog queries could hang up to `query_statement_timeout_ms` (`5000ms`); keeping HTTP requests free lets the API serve hundreds of concurrent reads smoothly.
- **How it works in QueryLens**: `backend/app/workers/celery_app.py` sets `task_acks_late=True` (re-queues if worker killed unexpectedly), `worker_prefetch_multiplier=1` (fair scheduling across fast vs slow plans), `task_soft_time_limit=45` / `task_time_limit=60`, `worker_cancel_long_running_tasks_on_connection_loss=True`, and exponential retry on transient `psycopg.OperationalError`. Every DB session binds `workspace_id` RLS explicitly.
- **Alternative approaches**: FastAPI `BackgroundTasks` (lost on API crash/restart and steals API event-loop worker threads) or RQ/Dramatiq.
- **Trade-offs**: Requires running a separate worker container (`docker-compose.prod.yml` `stop_grace_period: 75s`) and Redis broker, trading deployment simplicity for fault tolerance and job isolation.
- **Potential interviewer follow-up questions**:
  - *Why set `task_acks_late=True` and idempotent plan replacement in `analyze_query_task`?* (If a worker crashes mid-execution, Redis redelivers the unacknowledged task; idempotently checking `already_completed` and replacing recommendations safely prevents duplicate rows on retry.)

---

## 14. JWT Authentication and Refresh Rotation

- **Simple explanation**: Short-lived signed JWT access tokens live strictly in client JavaScript memory, backed by long-lived opaque refresh tokens stored hashed in PostgreSQL (`HttpOnly` cookie) that rotate on every refresh.
- **Why it was selected**: Storing JWTs in `localStorage` exposes credentials to any XSS script; keeping long-lived unrevokable JWTs prevents immediate logout/compromise containment.
- **How it works in QueryLens**: Passwords hash with Argon2id (`pwdlib`, dummy verify runs on missing accounts against timing attacks). Access JWTs carry strict `iss`, `aud`, `exp`, `iat`, `jti`, and `fid` (token family UUID). `POST /auth/refresh` locks the `refresh_tokens` row `FOR UPDATE`, revokes the used token (`replaced_by_token_id`), issues a child token, and if a previously rotated token is replayed, revokes the **entire** `family_id`, immediately invalidating both attacker and victim sessions via `is_token_family_active`.
- **Alternative approaches**: Server-side opaque session IDs only (requires DB/Redis session hit cleanly anyway—note we check family revocation!) or unrevokable long-lived JWTs in `localStorage`.
- **Trade-offs**: Keeping `fid` family revocation check adds one fast indexed lookup per authenticated call (easily cacheable in Redis with short TTL at huge scale) in exchange for instant compromise detection & session termination.
- **Potential interviewer follow-up questions**:
  - *What happens if two browser tabs simultaneously refresh on 401?* (Frontend `apiClient.ts` uses a shared single-flight `inflightRefresh` promise so only ONE `/auth/refresh` request executes concurrently, preventing self-inflicted reuse alerts!)

---

## 15. RBAC and PostgreSQL RLS

- **Simple explanation**: Two defense layers ensure users only access authorized workspaces: API-layer Role-Based Access Control (`owner`, `admin`, `member`, `viewer`) plus database-layer PostgreSQL Row-Level Security running as non-superuser `querylens_runtime`.
- **Why it was selected**: Even if a future API endpoint forgets a `WHERE workspace_id = :ws` filter, PostgreSQL itself refuses to return or modify another tenant's rows!
- **How it works in QueryLens**: `require_header_workspace_role` verifies `WorkspaceMember` in Postgres (never trusting `X-Workspace-Id` alone) and binds `SET LOCAL app.current_workspace_id` via SQLAlchemy's `after_begin` transaction hook (`database.py`). Alembic runs DDL as table owner `querylens`, while API/Celery runtime connects exclusively as `querylens_runtime` (`NOSUPERUSER`, `NOINHERIT`), subject to `workspace_isolation_*` policies on all 6 tenant tables.
- **Alternative approaches**: ORM-only `WHERE workspace_id = ...` filters or separate schema/database per tenant.
- **Trade-offs**: Shared schema + RLS scales cleanly to thousands of workspaces in one Postgres cluster while keeping migrations simple—requiring careful connection-pool discipline (`SET LOCAL` transaction-scoped GUC instead of session-level `SET` so pooled connections never leak tenant IDs!).
- **Potential interviewer follow-up questions**:
  - *Why did you use `SET LOCAL` instead of `SET` on pooled DB connections?* (In SQLAlchemy connection pools, session-level `SET` persists after returning a connection to the pool; `SET LOCAL` automatically resets when transactions commit/rollback.)

---

## 16. API Rate Limiting

- **Simple explanation**: Protects login/register against brute force and expensive analysis endpoints against resource exhaustion using an atomic Redis Lua sliding-window counter returning standard `429` + `Retry-After`.
- **Why it was selected**: Naive `INCR` + `EXPIRE` Python pipelines have race conditions between commands and suffer boundary-burst doubling on fixed windows.
- **How it works in QueryLens**: `RateLimitService` executes an atomic Redis Lua sorted-set script (`ZREMRANGEBYSCORE` -> `ZCARD` -> `ZADD` -> `PEXPIRE`), partitioning strict IP limits for `/auth/*`, verified JWT subject limits for standard `/api/v1/*`, and tight limits for `/queries/analyze` & `/benchmarks`. `extract_client_ip` ignores spoofable `X-Forwarded-For` headers unless the direct peer matches `TRUSTED_PROXY_IPS`.
- **Alternative approaches**: Nginx `limit_req` alone (no per-authenticated-user JWT key attribution) or in-process Python rate limiters (don't coordinate across multiple Uvicorn workers).
- **Trade-offs**: Slightly higher Redis command cost (`ZREMRANGEBYSCORE` + `ZADD` per request vs fixed counter), with configurable fail-open vs fail-closed (`RATE_LIMIT_AUTH_FAIL_CLOSED`) behavior when Redis is unreachable.
- **Potential interviewer follow-up questions**:
  - *How does a malicious user spoof `X-Forwarded-For`, and how did you stop it?* (Unless the connecting socket IP is explicitly listed in `trusted_proxy_ips_set`, QueryLens discards `X-Forwarded-For` completely and uses `request.client.host`.)

---

## 17. Benchmark Methodology

- **Simple explanation**: Compares baseline vs. rewritten queries cleanly while never mixing unitless PostgreSQL planner costs with millisecond execution runtimes.
- **Why it was selected**: Misleading tools often present PostgreSQL's `Total Cost: 2648.81` as "2.6 seconds", which is factually false (PostgreSQL cost units are relative page/CPU weights, not wall time).
- **How it works in QueryLens**: `benchmark_service.py` defaults to `planner_estimate` (`EXPLAIN (SUMMARY, FORMAT JSON)`), explicitly tags responses with `metric_basis: "planner_estimate" | "measured_runtime"`, and rejects `EXPLAIN (ANALYZE, BUFFERS)` with `403` unless the target is `is_demo=True` AND `allow_explain_analyze=True`. Real micro-benchmarks (`benchmark_phase3.py`, `benchmark_dsa.py`) run warmup iterations + median/p95 across synthetic `500k`-row datasets.
- **Alternative approaches**: Always run `EXPLAIN ANALYZE` unconditionally (risks heavy table locks/I/O DoS on unindexed queries).
- **Trade-offs**: Planner-only benchmarking stays safe (< 5 ms) and deterministic across CI runs without noisy CPU load jitter, whereas `ANALYZE` stays opt-in for controlled demo connections.
- **Potential interviewer follow-up questions**:
  - *Why can identical normalized cost numbers still show faster actual wall time, or vice versa?* (Cache warmups (`shared_hit` vs `shared_read`), parallel worker startup, and stale `pg_class` statistics can cause cardinality misestimates between planner cost and actual execution runtime.)

---

## 18. Performance Bottlenecks & Trade-Offs

- **Simple explanation**: Where QueryLens spends time today and what limits horizontal scaling.
- **How it works & Measured Bottlenecks**:
  - **PostgreSQL `EXPLAIN` target latency**: Network round-trip + planner stats inspection dominates async analysis (~5–50 ms per job vs `<1.2 ms` total for AST parse + plan parse + rules `R1`–`R10` combined!).
  - **Auth Argon2id hashing**: Intentionally CPU-hard (`~50–100 ms` per register/login) to resist offline GPU cracking; protected by tight `10 req/min` auth rate limit.
  - **Redis Lua & Cache**: Sub-millisecond overhead; Locust achieved `26 ms` p95 across 1,066 mixed API calls (`0.00%` error), and fresh prod Compose averaged `8.01 ms` (`8.41 ms` p95).
- **Trade-offs**: Synchronous `psycopg.connect` inside Celery (`tasks.py`) opens a fresh short TCP connection per job rather than maintaining persistent pooled connections to target DBs (avoids long-lived idle sockets against dynamic/external targets at small handshake cost; add `psycopg_pool` keyed by `(connection_id, host)` if target throughput scales >100 jobs/sec).
- **Potential interviewer follow-up questions**:
  - *If traffic grows 100x, what fails first?* (Celery worker concurrency on target DB connections and Redis `BRPOP` polling / Argon2id CPU on `/auth/login`; solved by scaling horizontal worker replicas, adding target connection pooling, and rate-limiting/offloading auth.)

---

## 19. Security Decisions

- **Simple explanation**: Multiple independent security boundaries (defense-in-depth) protect user accounts, tenant isolation, target databases, and HTTP traffic.
- **How it works in QueryLens**:
  - Fernet authenticated encryption for target DB credentials at rest; placeholder/weak key rejection at production startup (`validate_production_settings`).
  - `pglast` AST whitelist (`SelectStmt` only) + read-only DB role (`querylens_readonly`) + `SET LOCAL TRANSACTION READ ONLY` + timeouts + `ALLOWED_TARGET_HOSTS` SSRF allowlist.
  - `RequestSizeLimitMiddleware` enforcing streamed 1 MiB body caps (`413`), strict Nginx CSP/frame headers, `.map` blocking, `METRICS_BEARER_TOKEN` protection on `/metrics`, and `redact_sensitive_text` log sanitization.
- **Alternative approaches**: Trust frontend-only validation, allow arbitrary `postgres://` SSRF connection strings from UI forms, or skip RLS when RBAC exists.
- **Trade-offs**: Blocking arbitrary target hostnames by default (`ALLOWED_TARGET_HOSTS`) prevents external SSRF and accidental prod outages, requiring explicit allowlist opt-in when connecting additional staging PostgreSQL instances.
- **Potential interviewer follow-up questions**:
  - *Could a user still cause high CPU in `querylens_demo` with a valid read-only `SELECT` (e.g., cross-join cartesian bomb)?* (Without `ANALYZE`, PostgreSQL ONLY plans the query without executing tuples; when `allow_explain_analyze=True`, `statement_timeout=5000ms` and `lock_timeout=1000ms` bound resource consumption.)

---

## 20. Future Improvements

- **Simple explanation**: Clear, high-leverage roadmap extensions once a dedicated target staging workflow exists.
- **Why it was selected**: Keeps Phase 0–6 focused, verified, and maintainable without premature over-engineering.
- **Concrete Extensions**:
  1. **Hypothetical Index Evaluation (`hypopg`)**: Test candidate B-tree/composite index improvements virtually on PostgreSQL planners without physically writing indexes or locking tables.
  2. **SSE / WebSocket Job Streaming**: Push live analysis progress updates to the SQL Workspace instead of short-interval polling.
  3. **`pg_stat_statements` Collector Agent**: Lightweight read-only daemon importing historical top production digests safely into QueryLens workspaces for continuous `R6` drift tracking.
  4. **Historical Trend Charts & Alert Webhooks**: Slack/webhook alerts when `SlidingWindowLatencyDetector` detects sustained MAD regressions on tracked fingerprints.
  5. **PgBouncer / Managed Connection Pooling**: Note `transaction` pooling mode (`PgBouncer`) requires explicit transaction-scoped `SET LOCAL app.current_workspace_id`—which QueryLens *already* enforces cleanly via `after_begin`!
- **Potential interviewer follow-up questions**:
  - *Would QueryLens RLS break behind PgBouncer in transaction pooling mode?* (No! Because QueryLens uses transaction-local `set_config('app.current_workspace_id', :ws_id, true)` triggered on `after_begin` rather than session-scoped `SET`, it is naturally transaction-pooler compatible.)

# QueryLens Task Tracker

## Phase 0: Project Analysis & Planning
- [x] Inspect workspace, runtimes (Python 3.12, Node 25, Docker 29), and ports
- [x] Initialize Git repository (`main`) and `.gitignore`
- [x] Create `docs/implementation-plan.md`
- [x] Create `docs/architecture.md`
- [x] Create `docs/database-design.md`
- [x] Create `docs/security.md`
- [x] Create `docs/tasks.md`

## Phase 1: Foundation
- [x] Establish monorepo directory tree (`frontend/`, `backend/`, `analyzer/`, `database/`, `infrastructure/`, `.github/workflows/`)
- [x] Pin Python dependencies (`backend/requirements.txt`, `analyzer/pyproject.toml`) and verify install in Python 3.12 venv
- [x] Implement FastAPI core config, Fernet encryption, structured logging, database session setup, and health endpoints
- [x] Implement all 9 SQLAlchemy 2.x ORM models (`users`, `workspaces`, `workspace_members`, `db_connections`, `query_runs`, `query_plans`, `recommendations`, `saved_queries`, `benchmark_runs`)
- [x] Create and run initial Alembic migration (tables, composite indexes, RLS policies)
- [x] Create Celery worker entrypoint and ping/health check task
- [x] Create Controlled Demo Target DB schema, `querylens_readonly` role, and initial seed script
- [x] Scaffold React + TypeScript + Vite + Tailwind CSS v4 frontend with dark-first shell and live health integration
- [x] Configure Docker Compose (`app-postgres`, `demo-postgres`, `redis`, `backend`, `worker`, `frontend`, `nginx`) and `.env.example`
- [x] Create GitHub Actions CI workflows
- [x] Verify full stack startup, DB migrations, health checks, and initial backend + frontend tests

## Phase 2: First Working Vertical Slice
- [x] `pglast` single-statement read-only SELECT validator & AST extractor (`analyzer/parser/sql_parser.py`, `ast_extractor.py`)
- [x] Query validation, connection listing, async analysis submission, job status, and execution plan API endpoints (`backend/app/api/v1/queries.py`, `connections.py`)
- [x] Celery worker `EXPLAIN (SUMMARY, FORMAT JSON)` execution against `querylens_demo` via `querylens_readonly` with timeouts, retries, and idempotency
- [x] Execution plan parser, tree layout coordinates, and summary metrics (`analyzer/execution_plan/`)
- [x] Deterministic 50k/20k/100k/500k demo dataset (`database/seeds/02_seed_benchmark.sql`) and verified sample queries (`database/sample_queries/starter.sql`)
- [x] Frontend Monaco SQL Editor + React Flow interactive execution-plan tree and node inspector (`SqlWorkspacePage.tsx`, `ExecutionPlanPage.tsx`)
- [x] Unit tests and real PostgreSQL + Celery end-to-end integration tests (`backend/tests_integration/test_vertical_slice_e2e.py`)

## Phase 3: SQL Analysis & Optimization Rules (R1–R5)
- [x] AST-aware literal normalization & SHA-256 fingerprinting (`analyzer/parser/fingerprint.py`)
- [x] Plan cost distribution, sort/join summaries, and documented hotspot scoring (`analyzer/execution_plan/metrics.py`)
- [x] Independent optimization rules R1–R5 (`analyzer/optimizer/rules/r1_indexing.py` .. `r5_buffer_reads.py`), deduplication, and relevance ranking (`analyzer/optimizer/recommendation_engine.py`, `scoring.py`)
- [x] Persisted recommendations in Celery pipeline + `GET /api/v1/queries/{id}/recommendations` with workspace isolation check
- [x] Frontend Recommendations view (`RecommendationsList.tsx`, `RecommendationsPage.tsx`, Workspace `Recommendations` tab) with severity & category filters
- [x] Independent unit tests per rule, integration E2E verification, and benchmark recording (`docs/benchmarks.md`)

## Phase 4: Advanced Engineering, DSA & Benchmarking
- [x] Rules R6–R10 (`Repeated fingerprints`, `SELECT *`, `Correlated subqueries`, `Large OFFSET`, `Unsuitable index design`)
- [x] Custom DSA implementations (O(1) LRU Cache, O(log K) Indexed Min-Heap Top-K, Workspace-Isolated Trie Autocomplete, O(V) Post-Order Subtree Traversal, Sliding Window Latency Detector) & DSA benchmark comparisons
- [x] Two-tier Redis + LRU caching, invalidation, hit/miss metrics, Query History (`/queries/history`), Saved Queries (`/saved-queries`), Autocomplete (`/queries/autocomplete`), and Benchmarks (`/benchmarks`) APIs & Frontend pages
- [x] Route/vendor bundle code splitting, backend unit coverage >=85%, live Postgres + Redis E2E tests, and Locust load testing

## Phase 5: Production Auth, Security Hardening & QA
- [x] Argon2id + PyJWT authentication, rotating `refresh_tokens` (Alembic `0002_phase5_auth_rls`), reuse detection, family revocation, and HttpOnly refresh cookies (`/auth/*`, `/users/me`)
- [x] Workspace CRUD, RBAC (`owner`/`admin`/`member`/`viewer`), anti-escalation guards, and full auth/RBAC protection across all existing workspace endpoints (`/workspaces`, `/connections`, `/queries/*`, `/saved-queries`, `/benchmarks`)
- [x] Non-superuser `querylens_runtime` DB connections enforcing PostgreSQL RLS via transaction-local `after_begin` `SET LOCAL app.current_workspace_id` + live pool isolation & Celery worker RLS tests
- [x] Atomic Redis Lua sliding-window rate limiting, pure-ASGI body size caps, strict CORS, security headers, and log secret redaction
- [x] Frontend Login/Registration, AuthGuard, single-flight 401 refresh, Header workspace switcher, Connections live probe, RBAC Settings UI, Vitest tests, Playwright Chromium E2E suite, and Phase 5 security tests

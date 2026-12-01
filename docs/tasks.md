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
- [ ] AST normalization & SHA-256 fingerprinting
- [ ] Plan tree traversals, hotspot scoring, and expanded plan metrics
- [ ] Rules R1–R5 with evidence & trade-offs + comprehensive unit tests

## Phase 4: Advanced Engineering, DSA & Benchmarking
- [ ] Rules R6–R10
- [ ] Custom DSA implementations (LRU Cache, Top-K Min-Heap, Trie, Plan Tree, Sliding Window)
- [ ] Query history, Redis caching, Celery retries, 20+ benchmark queries, and recorded benchmark report

## Phase 5: Production Auth, Security Hardening & QA
- [ ] JWT authentication & workspace RBAC endpoints
- [ ] Rate limiting, RLS enforcement verification, >=85% backend test coverage, Playwright E2E, Locust/k6 load tests
- [ ] Complete API documentation, benchmark reports, and screenshots

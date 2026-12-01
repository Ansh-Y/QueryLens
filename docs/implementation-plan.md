# QueryLens Implementation Plan

## Phased Delivery Roadmap

### Phase 0: Project Analysis & Planning (Current)
- Inspect runtime toolchain (Python 3.12, Node 25, Docker Desktop, `uv`, `npm`).
- Initialize Git repository (`main` branch) and `.gitignore`.
- Document system architecture, database schema & RLS design, security model, phased roadmap, and task tracker.
- Decide dependency strategy and lockfile practices.

### Phase 1: Monorepo Foundation & Infrastructure (Current)
- Establish modular monorepo structure (`frontend/`, `backend/`, `analyzer/`, `database/`, `infrastructure/`, `docs/`, `.github/workflows/`).
- Set up `analyzer/` as an installable Python package (`querylens-analyzer`) with placeholder module boundaries.
- Set up FastAPI backend (`backend/`) with layered architecture, Pydantic v2 settings, Fernet credential encryption utilities, SQLAlchemy 2.x async/sync database session management, Celery app skeleton, and health-check endpoints (`/health`, `/api/v1/health`, `/api/v1/health/ready`).
- Define all 9 PostgreSQL Application DB models and initial Alembic migration (including composite indexes and Row-Level Security policies).
- Set up Controlled Target Demo Database (`querylens_demo`) initialization DDL, least-privilege `querylens_readonly` role, and initial schema/seed script.
- Scaffold React 19 + TypeScript + Vite + Tailwind CSS v4 frontend (`frontend/`) with dark-first developer-tool layout, React Router navigation shell, TanStack Query client, Zustand store, and live backend health status indicator.
- Configure Docker Compose (`app-postgres`, `demo-postgres`, `redis`, `backend`, `worker`, `frontend`, `nginx` profile) and `.env.example`.
- Add initial GitHub Actions CI workflows (`backend-ci.yml`, `frontend-ci.yml`, `docker-ci.yml`, `security-ci.yml`, `integration-ci.yml`).
- Verify local + Docker Compose startup, migrations, health endpoints, and initial pytest/vitest/typecheck suites.

### Phase 2: First Working Vertical Slice
- Implement `analyzer.parser` (`pglast` single-statement SELECT parser & validator).
- Implement `POST /api/v1/queries/validate` and `POST /api/v1/queries/analyze` + `GET /api/v1/queries/jobs/{id}` + `GET /api/v1/queries/{id}/plan`.
- Implement Celery worker execution against `querylens_demo` using `querylens_readonly` (`SET TRANSACTION READ ONLY`, `statement_timeout`, `lock_timeout`, `EXPLAIN (FORMAT JSON)`).
- Persist `query_runs` and `query_plans` in `querylens_app`.
- Wire SQL Workspace in frontend with Monaco Editor and React Flow plan visualization of real PostgreSQL JSON plans.
- Add end-to-end integration test verifying real PostgreSQL `EXPLAIN` execution through Celery.

### Phase 3: SQL Analysis & Deterministic Rule Engine
- Complete AST-aware SQL normalization and SHA-256 structural fingerprinting (`analyzer/parser/fingerprint.py`).
- Complete recursive Execution Plan Tree builder, pre/post-order traversals, node metric extraction, and expensive-node identification (`analyzer/execution_plan/`).
- Implement Optimization Rules R1–R5 (`analyzer/optimizer/rules/`) with evidence payloads, trade-offs, confidence scoring, and unit tests for every rule.

### Phase 4: Advanced Engineering, DSA & Benchmarking
- Complete Optimization Rules R6–R10.
- Implement custom DSA modules from scratch with complexity docs and edge-case tests:
  - `LRUCache` (Hash Map + Doubly Linked List, O(1))
  - `TopKSlowQueries` (Min-Heap, O(N log K))
  - `SQLAutocompleteTrie` (Trie, O(L))
  - `PlanDependencyTree` (Tree traversal & metric aggregation, O(V))
  - `LatencySpikeDetector` (Sliding Window)
- Integrate Redis distributed caching + local LRU cache, query history pagination, and before/after benchmark comparison workflows.
- Implement Celery retries with exponential backoff, idempotency keys, and worker health monitoring.
- Build deterministic PostgreSQL benchmark dataset (`100k` orders, `50k` customers, `500k` order items, `20k` products) and 20+ benchmark queries; record real metrics in `docs/benchmarks.md`.

### Phase 5: Production Security, Auth & Full QA
- Implement JWT auth (`/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/users/me`) and workspace RBAC (`/workspaces`, `/connections`).
- Enforce RLS session scoping (`app.current_workspace_id`) and Redis-backed API rate limiting.
- Expand backend test coverage to >=85%, React Testing Library suites, Playwright E2E journey tests, and k6/Locust load tests.
- Finalize complete API documentation, screenshots, and benchmark reports.

---

## Major Technical Decisions & Trade-offs

| Decision | Choice | Alternative Rejected | Rationale |
|---|---|---|---|
| **PostgreSQL Driver** | `psycopg[binary]` v3 (unified async & sync) | `asyncpg` + `psycopg2` dual stack | `psycopg` v3 natively supports SQLAlchemy 2.x async (`AsyncEngine`) and sync (`Engine` for Alembic/Celery) with one dependency, clean `SET LOCAL` transaction semantics, and binary wheels. |
| **SQL Parser** | `pglast` (`libpg_query`) | `sqlparse` / Regex | `pglast` binds PostgreSQL's actual C parser, guaranteeing PostgreSQL grammar accuracy and exact AST inspection for security enforcement. |
| **Analyzer Packaging** | Installable package `analyzer/` (`pyproject.toml`) | Ad-hoc `sys.path` imports | Allows FastAPI, Celery workers, and standalone benchmark scripts to share tested code cleanly inside containers and CI. |
| **Background Execution** | Celery + Redis | FastAPI `BackgroundTasks` | Celery provides durable queues, process isolation from web workers, exponential retry backoff, timeouts, and horizontal worker scaling. |
| **Credential Storage** | Application-layer Fernet encryption (`cryptography`) | Plaintext or DB-side pgcrypto only | Keeps encryption key outside the database (`CREDENTIAL_ENCRYPTION_KEY`); DB compromise alone does not expose target passwords. |
| **Tenant Isolation** | Application RBAC + `workspace_id` RLS policies | Application-layer WHERE filters only | Denormalizing `workspace_id` onto workspace-owned tables enables single-table PostgreSQL RLS defense-in-depth without cross-table RLS joins. |

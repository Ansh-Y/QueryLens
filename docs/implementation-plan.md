# QueryLens Implementation Plan

## Phased Delivery Roadmap

### Phase 0: Project Analysis & Planning (Completed)
- Inspect runtime toolchain (Python 3.12, Node 25, Docker Desktop, `uv`, `npm`).
- Initialize Git repository (`main` branch) and `.gitignore`.
- Document system architecture, database schema & RLS design, security model, phased roadmap, and task tracker.
- Decide dependency strategy and lockfile practices.

### Phase 1: Monorepo Foundation & Infrastructure (Completed)
- Establish modular monorepo structure (`frontend/`, `backend/`, `analyzer/`, `database/`, `infrastructure/`, `docs/`, `.github/workflows/`).
- Set up `analyzer/` as an installable Python package (`querylens-analyzer`) with placeholder module boundaries.
- Set up FastAPI backend (`backend/`) with layered architecture, Pydantic v2 settings, Fernet credential encryption utilities, SQLAlchemy 2.x async/sync database session management, Celery app skeleton, and health-check endpoints (`/health`, `/api/v1/health`, `/api/v1/health/ready`).
- Define all 9 PostgreSQL Application DB models and initial Alembic migration (including composite indexes and Row-Level Security policies).
- Set up Controlled Target Demo Database (`querylens_demo`) initialization DDL, least-privilege `querylens_readonly` role, and initial schema/seed script.
- Scaffold React 19 + TypeScript + Vite + Tailwind CSS v4 frontend (`frontend/`) with dark-first developer-tool layout, React Router navigation shell, TanStack Query client, Zustand store, and live backend health status indicator.
- Configure Docker Compose (`app-postgres`, `demo-postgres`, `redis`, `backend`, `worker`, `frontend`, `nginx` profile) and `.env.example`.
- Add initial GitHub Actions CI workflows (`lint-typecheck.yml`, `backend-tests.yml`, `frontend-tests.yml`, `docker-build.yml`, `security-checks.yml`, `integration-tests.yml`).
- Verify local + Docker Compose startup, migrations, health endpoints, and initial pytest/vitest/typecheck suites.

### Phase 2: First Working Vertical Slice (Completed)
- Implement `analyzer.parser` (`pglast` single-statement read-only SELECT validator, writeable-CTE/locking/function policy checks, and AST metadata extraction).
- Implement `analyzer.execution_plan` (`plan_parser.py`, `plan_tree.py`, `metrics.py`) normalizing PostgreSQL `EXPLAIN (SUMMARY, FORMAT JSON)` into hierarchical trees, summary metrics, and positioned React Flow graphs.
- Implement `GET /api/v1/connections`, `POST /api/v1/queries/validate`, `POST /api/v1/queries/analyze`, `GET /api/v1/queries/jobs/{id}`, and `GET /api/v1/queries/{id}/plan`.
- Implement Celery worker execution (`querylens.queries.analyze`) against `querylens_demo` using `querylens_readonly` (`SET LOCAL TRANSACTION READ ONLY`, `statement_timeout`, `lock_timeout`, `EXPLAIN (SUMMARY, FORMAT JSON)`) with retry backoff and idempotency.
- Persist `query_runs` and `query_plans` in `querylens_app` and expand `querylens_demo` to `50,000` customers, `20,000` products, `100,000` orders, and `500,000` order items.
- Wire SQL Workspace and Execution Plan Explorer in `frontend/` with Monaco Editor, React Flow interactive tree, and node inspector side panel.
- Verify end-to-end PostgreSQL `EXPLAIN` pipeline via automated integration tests (`backend/tests_integration/test_vertical_slice_e2e.py`).

### Phase 3: SQL Analysis & Deterministic Rule Engine (Completed)
- Complete AST-aware SQL literal normalization and SHA-256 structural fingerprinting (`analyzer/parser/fingerprint.py`).
- Extend execution-plan tree metrics with cost distribution, sort/join summaries, and documented planner/hybrid hotspot scoring (`analyzer/execution_plan/`).
- Implement independent deterministic Optimization Rules R1–R5 (`analyzer/optimizer/rules/`), relevance scoring, and deduplication (`analyzer/optimizer/recommendation_engine.py`, `scoring.py`) with unit tests for every rule.
- Persist recommendations from the Celery pipeline, expose `GET /api/v1/queries/{id}/recommendations` with workspace isolation enforcement, integrate React Recommendations UI + filters, and record analyzer micro-benchmarks in `docs/benchmarks.md`.

### Phase 4: Advanced Engineering, DSA & Benchmarking (Completed)
- Implement Optimization Rules R6–R10 (`R6` Repeated Expensive Fingerprints, `R7` `SELECT *`, `R8` Correlated Subqueries, `R9` Large `OFFSET`, `R10` Unsuitable Index Design) backed by AST scope/predicate extraction and workspace fingerprint telemetry.
- Implement custom DSA modules from scratch (`analyzer/algorithms/`) and execution-plan traversal extensions with complexity docs, edge-case unit tests, and benchmark comparisons (`infrastructure/scripts/benchmark_dsa.py`):
  - `LRUCache` (Hash Map + Sentinel Doubly Linked List, O(1))
  - `IndexedMinHeap` & `TopKSlowQueries` (O(log K) insertion & in-place duplicate updates)
  - `SQLAutocompleteTrie` (O(L) case-normalized prefix lookup with strict workspace scoping)
  - `compute_subtree_metrics` (O(V) post-order subtree aggregation & expensive branch detection)
  - `SlidingWindowLatencyDetector` (Rolling Z-score + Modified Z-score statistical spike detector per workspace/fingerprint)
- Implement two-tier workspace-isolated `CacheService` (L1 LRU + Redis L2, explicit TTLs, generation-counter list invalidation, worker completion/failure invalidation, hit/miss telemetry `/health/cache`, graceful Redis outage fallback).
- Implement workspace-isolated `GET /api/v1/queries/history`, `GET /api/v1/queries/autocomplete`, `/api/v1/saved-queries` CRUD, and `/api/v1/benchmarks` (planner-only `EXPLAIN` default + gated `EXPLAIN ANALYZE` safety checks), plus matching React pages and Monaco autocomplete integration.
- Optimize frontend production bundle via route-level `React.lazy` splitting and Vite/Rolldown vendor chunks (`88.58 kB` entry JS chunk, zero >500 kB chunks), raise backend unit coverage to >=85%, and run controlled Locust API load testing (`docs/benchmarks.md`).

### Phase 5: Production Security, Auth & Full QA (Completed)
- Implement Argon2id authentication, strict PyJWT access tokens (`iss`/`aud`/`exp`/`jti`/`fid`), rotating SHA-256 hashed refresh tokens with reuse-detection family revocation (`refresh_tokens`, Alembic `0002_phase5_auth_rls`), HttpOnly cookies, and `/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/users/me`.
- Implement multi-tenant Workspace CRUD and RBAC (`owner`, `admin`, `member`, `viewer`) across `/workspaces` and `/workspaces/{id}/members*` with privilege-escalation and last-owner guards, protecting all `/connections`, `/queries/*`, `/saved-queries`, and `/benchmarks` routes.
- Switch runtime FastAPI and Celery worker database engines to the non-superuser `querylens_runtime` role enforcing PostgreSQL RLS via transaction-local `SET LOCAL app.current_workspace_id` (`after_begin` listener) and verify zero pool leakage against live PostgreSQL.
- Harden API security with atomic Redis Lua sliding-window rate limiting, pure-ASGI request body size limits (`413`), strict CORS allowlists, security headers, and log secret redaction.
- Build full frontend Authentication, route guards, single-flight silent 401 refresh, Header Workspace Switcher/Creator, Connections health probe, RBAC Settings member management, and role-aware controls, verified via Vitest, security tests, and Playwright Chromium E2E against live Docker Compose.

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

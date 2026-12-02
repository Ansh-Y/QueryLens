# QueryLens

**SQL Performance Analyzer & Database Optimization Platform**

QueryLens helps developers diagnose slow PostgreSQL queries by parsing SQL ASTs with `pglast`, normalizing query structures to SHA-256 fingerprints, executing controlled `EXPLAIN` plans asynchronously via Celery and Redis, visualizing execution trees with React Flow, running custom DSA telemetry engines, and generating deterministic, evidence-backed optimization recommendations (`R1`–`R10`).

> **Current Milestone:** Phase 5 Complete (Production Auth with Argon2id + PyJWT + Rotating Refresh Tokens & Reuse Detection, Workspace RBAC [`owner`/`admin`/`member`/`viewer`], Non-Superuser Runtime PostgreSQL RLS Enforcement, Atomic Redis Lua Sliding-Window Rate Limiting, CORS & Body-Size Hardening, React Auth/Workspace/RBAC UI, Playwright Chromium E2E, and Security Suite — alongside Phases 1–4 AST Analysis, R1–R10 Rules, Custom DSAs, and Benchmarking).

---

## Architecture

```
React + TypeScript SPA  ──▶  FastAPI API (/api/v1)  ──▶  PostgreSQL (querylens_app)
(Monaco, React Flow)               │                       (Plans, Recommendations, RLS)
                                   ▼
                              Redis Queue  ──▶  Celery Worker  ──▶  PostgreSQL (querylens_demo)
                                               (analyzer pkg)      (querylens_readonly, 50k/20k/100k/500k)
```

For full details, see:
- [Architecture](docs/architecture.md)
- [Implementation Plan](docs/implementation-plan.md)
- [Task Tracker](docs/tasks.md)
- [Database Design](docs/database-design.md)
- [Security Architecture](docs/security.md)
- [API Documentation](docs/api-documentation.md)
- [Benchmarks](docs/benchmarks.md)

---

## Key Implemented Features (Phases 1–4)

- **PostgreSQL AST Validation & Fingerprinting (`analyzer/parser/`)**: `pglast`-based single-statement read-only `SELECT` validator rejecting DML/DDL/transactions/writeable CTEs/locks/unsafe functions, plus AST literal normalization, scope-aware correlation/predicate extraction, and SHA-256 structural fingerprinting.
- **Execution Plan Tree, Subtree Traversal & Hotspot Scoring (`analyzer/execution_plan/`)**: Parses PostgreSQL `EXPLAIN (FORMAT JSON)` into positioned React Flow graphs with O(V) post-order subtree metrics, expensive branch detection, cost distributions, sort/join summaries, and documented hotspot scores.
- **Deterministic Rule Engine R1–R10 (`analyzer/optimizer/`)**:
  - `R1`: Selective sequential scan indexing opportunities
  - `R2`: Expensive sort operations and ordered index considerations
  - `R3`: Estimated vs. actual row cardinality mismatch
  - `R4`: Potentially inefficient nested-loop joins
  - `R5`: High shared buffer reads
  - `R6`: Repeated expensive query fingerprints (combines workspace run frequency with cost/runtime; ignores frequent cheap queries)
  - `R7`: `SELECT *` / `alias.*` wildcard projections (ignoring `COUNT(*)` and `EXISTS (SELECT * ...)`)
  - `R8`: AST- & plan-verified correlated subqueries (respecting PG Semi/Anti join decorrelation; warns against blind joins)
  - `R9`: Large `OFFSET` pagination with keyset/cursor alternatives
  - `R10`: Unsuitable index design (redundant/prefix indexes, mismatched column order, missing composite extensions without auto-DDL)
- **Custom Data Structures (`analyzer/algorithms/`)**: Hash-Map + Doubly Linked List `LRUCache` O(1), `IndexedMinHeap` / `TopKSlowQueries` O(log K), workspace-isolated `SQLAutocompleteTrie` O(L), `compute_subtree_metrics` post-order tree analysis O(V), and statistical `SlidingWindowLatencyDetector`.
- **Two-Tier Redis Caching, History, Saved Queries & Benchmarking**: FastAPI REST endpoints for `/connections`, `/queries/validate`, `/queries/analyze`, `/queries/jobs/{id}`, `/queries/{id}/plan`, `/queries/{id}/recommendations`, `/queries/history`, `/queries/autocomplete`, `/saved-queries`, `/benchmarks`, and `/health/cache`; Celery worker + graceful Redis L2 / LRU L1 fallback; and lazy-split React Workspace, History, Saved Queries, Execution Plan Explorer, and Benchmarks UI.

- **Production Auth & Workspace RBAC (Phase 5)**: Argon2id password hashing (`pwdlib`), PyJWT access tokens (`iss`/`aud`/`exp`/`jti`/`fid` verification), opaque 384-bit rotating refresh tokens persisted as SHA-256 hashes in `refresh_tokens` with reuse-detection family revocation, HttpOnly cookie + memory-only access token handling, multi-tenant workspaces with `owner`/`admin`/`member`/`viewer` RBAC permissions, and live React Auth, Workspace Switcher, Connections probe, and Member Administration UI.
- **PostgreSQL Runtime RLS & API Hardening**: Runtime API and Celery worker sessions connect via non-superuser `querylens_runtime` (`NOSUPERUSER`, `NOINHERIT`) and bind transaction-local `SET LOCAL app.current_workspace_id` across all 6 workspace-owned tables; protected by atomic Redis Lua sliding-window rate limiting (`429` + `Retry-After`), pure-ASGI request size caps (`413`), strict CORS allowlists, security headers, and log secret redaction.

---

## Quick Start (Docker Compose)

1. Copy the example environment file and configure keys:
   ```bash
   cp .env.example .env
   ```
2. Start the full stack:
   ```bash
   docker compose up --build -d
   ```
3. Seed the benchmark demo dataset (`50k` customers, `20k` products, `100k` orders, `500k` order items) if not already initialized:
   ```bash
   make seed-demo
   ```
4. Verify endpoints:
   - Frontend: `http://localhost:5173` (sign up via `/register` or sign in at `/login`)
   - Backend Health: `http://localhost:8000/api/v1/health/ready`
   - OpenAPI Docs: `http://localhost:8000/docs`

---

## Testing & Benchmarking Commands

- `make lint` — Run Ruff lint/format checks, Mypy (`backend/app`, `analyzer`), ESLint, and TypeScript (`tsc -b`)
- `make test` — Run `analyzer/tests`, `backend/tests` (with coverage), and `frontend` Vitest suite
- `make test-integration` — Run real PostgreSQL + Redis + Celery E2E integration, RLS isolation, and live security tests against Docker Compose
- `make test-e2e` — Run headless Chromium Playwright E2E tests against live Docker Compose (`cd frontend && npm run test:e2e`)
- `.venv/bin/python infrastructure/scripts/benchmark_phase3.py` — Run analyzer rule micro-benchmarks against `querylens_demo`
- `PYTHONPATH=. .venv/bin/python infrastructure/scripts/benchmark_dsa.py` — Compare custom DSA implementations against naive baselines
- `.venv/bin/locust -f infrastructure/load-tests/locustfile.py --host http://localhost:8000 --users 12 --spawn-rate 6 --run-time 20s --headless` — Run controlled Locust load tests against live API containers

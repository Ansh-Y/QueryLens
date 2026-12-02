# QueryLens Architecture

## Overview

QueryLens is a SQL Performance Analyzer and Database Optimization Platform designed around a strict separation between the **control plane (Application Database)** and the **analyzed target data plane (Controlled Target PostgreSQL Database)**.

```
                         ┌──────────────────────────────┐
                         │   React + TypeScript SPA     │
                         │ (Vite, Monaco, React Flow,   │
                         │  Recharts, TanStack Query)   │
                         └──────────────┬───────────────┘
                                        │ HTTP / REST (/api/v1)
                                        ▼
                         ┌──────────────────────────────┐
                         │      Nginx / FastAPI API     │
                         │  - Auth & Workspace RBAC     │
                         │  - Connection Allowlist      │
                         │  - SQL Pre-Validation        │
                         │  - Rate Limiting & Metrics   │
                         └──────┬───────────────┬───────┘
                                │               │
                 SQLAlchemy 2.x │               │ Task Enqueue
                                ▼               ▼
             ┌──────────────────────┐   ┌───────────────────────┐
             │  PostgreSQL (App DB) │   │    Redis (Broker &    │
             │  - Users, Workspaces │   │  Distributed Cache)   │
             │  - Encrypted Conns   │   └───────────┬───────────┘
             │  - Query Runs/Plans  │               │
             │  - Recommendations   │               ▼
             │  - Benchmarks & RLS  │   ┌───────────────────────┐
             └──────────▲───────────┘   │     Celery Worker     │
                        │               │  1. pglast AST Parse  │
                        │ Persist       │  2. SHA-256 Fingerpr. │
                        └───────────────┤  3. EXPLAIN (JSON)    │
                                        │  4. Plan Tree Builder │
                                        │  5. Rule Engine       │
                                        └───────────┬───────────┘
                                                    │ Read-only role,
                                                    │ timeouts & limits
                                                    ▼
                                        ┌───────────────────────┐
                                        │ Controlled Demo Target│
                                        │ PostgreSQL Database   │
                                        └───────────────────────┘
```

## Architectural Principles

1. **Control-Plane / Data-Plane Isolation**:
   - The Application PostgreSQL database (`querylens_app`) stores users, workspaces, memberships, encrypted connection configs, query runs, parsed plans, recommendations, saved queries, and benchmarks.
   - User-submitted SQL is **never** executed against `querylens_app`.
   - Target queries are executed only against explicitly allowlisted target PostgreSQL instances (initially the controlled Dockerized demo database `querylens_demo`) via a dedicated least-privilege read-only role.

2. **Installable Shared Analyzer Package (`analyzer/`)**:
   - The `analyzer/` directory is structured as an installable Python package (`querylens-analyzer`) with its own `pyproject.toml`.
   - Both the FastAPI API (for synchronous SQL validation/fingerprinting) and Celery workers (for plan tree construction and recommendation scoring) import `analyzer` cleanly without path manipulation.
   - This enables independent unit testing and benchmarking of parsing, execution-plan analysis, custom algorithms, and optimization rules.

3. **Asynchronous Non-Blocking Execution**:
   - Query analysis involves network I/O, target DB planning/execution, plan tree normalization, and rule evaluation.
   - FastAPI validates and persists a `query_runs` record immediately (`202 Accepted` in Phase 2+) and dispatches work to Celery over Redis so web workers never block on long-running `EXPLAIN` calls.

4. **Layered Backend Architecture**:
   - `api/v1/`: HTTP routing, request parsing, status codes, dependency injection.
   - `schemas/`: Pydantic v2 request/response contracts.
   - `services/`: Business logic, transaction coordination, orchestration.
   - `repositories/`: Data-access queries over SQLAlchemy 2.x models.
   - `models/`: Declarative SQLAlchemy 2.x ORM models and database constraints.
   - `workers/`: Celery application, retry policies, structured logging, health checks.
   - `core/`: Settings, security primitives, encryption, structured logging, database engines.

5. **Database Migrations Strategy**:
   - `backend/alembic/` manages versioned schema migrations for the Application Database (`querylens_app`).
   - `database/schema/` and `database/migrations/` manage DDL, read-only role creation, and schema evolution for the Controlled Demo Target Database (`querylens_demo`).
   - This prevents migration history collisions between the control plane and target benchmark datasets.

## Monorepo Layout

- `frontend/`: React + TypeScript SPA built with Vite and Tailwind CSS.
- `backend/`: FastAPI API, SQLAlchemy 2.x models, Alembic migrations, Celery workers.
- `analyzer/`: Standalone SQL parser (`pglast`), fingerprinter, plan tree builder, custom DSA modules, and deterministic optimization rule engine.
- `database/`: Target demo DB schema DDL, deterministic seed generators, target DB migration notes, and sample SQL workload.
- `infrastructure/`: Dockerfiles, Nginx reverse proxy config, DSA/Phase-3 benchmark scripts, Locust load tests, and service wait/init scripts.
- `docs/`: Technical architecture, database design, security model, API documentation, implementation plan, and benchmarks.
- `.github/workflows/`: Modular CI workflows for backend, frontend, integration, Docker builds, and dependency security checks.

## Two-Tier Caching & DSA Pipeline Architecture (Phase 4)

- **Cache Service (`backend/app/services/cache_service.py`)**:
  - **L1 In-Process LRU (`LRUCache`, O(1) Hash Map + Doubly Linked List, capacity=256)**: Fast in-memory read-through layer with local TTL expiration (`10s` degraded TTL when Redis is down) so single-process bursts avoid network round-trips.
  - **L2 Distributed Redis**: JSON payloads stored strictly under workspace-prefixed keys (`ql:v1:ws:{workspace_id}:{namespace}:{item_key}`) with explicit TTLs (`validate=600s`, `plan=300s`, `recs=300s`, `benchmarks=60s`, `history=30s`).
  - **Generation-Token Invalidation**: List caches (`history`, `benchmarks`) embed monotonic per-workspace generation counters (`ql:v1:ws:{ws_id}:gen:{namespace}`), incremented atomically on job submission, benchmark creation, or Celery worker completion/failure without O(N) `KEYS` scans.
  - **Graceful Degradation**: All Redis exceptions are caught cleanly, incrementing `redis_errors` metrics while falling back transparently to L1/PostgreSQL.
- **Custom DSA Integrations (`analyzer/algorithms/`, `analyzer/execution_plan/`)**:
  - `IndexedMinHeap` + `TopKSlowQueries` rank recurring expensive fingerprints across history telemetry in O(log K) per update.
  - `SQLAutocompleteTrie` delivers O(L) prefix completions scoped strictly to authorized workspace catalog objects.
  - `compute_subtree_metrics` executes a single O(V) post-order traversal to compute subtree cost shares and highlight expensive branches in React Flow.
  - `SlidingWindowLatencyDetector` evaluates rolling Z-score + Modified Z-score spikes per `(workspace_id, sql_fingerprint)`.

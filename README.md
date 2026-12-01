# QueryLens

**SQL Performance Analyzer & Database Optimization Platform**

QueryLens helps developers diagnose slow PostgreSQL queries by parsing SQL ASTs with `pglast`, normalizing query structures to SHA-256 fingerprints, executing controlled `EXPLAIN` plans asynchronously via Celery and Redis, visualizing execution trees with React Flow, and generating deterministic, evidence-backed optimization recommendations.

> **Current Milestone:** Phase 3 Complete (SQL Fingerprinting, Execution Plan Hotspot Analysis, Deterministic Optimization Rules R1–R5, Recommendation Persistence & API, Interactive Monaco + React Flow + Recommendations UI, and Verified PostgreSQL E2E Pipeline).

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

## Key Implemented Features (Phases 1–3)

- **PostgreSQL AST Validation & Fingerprinting (`analyzer/parser/`)**: `pglast`-based single-statement read-only `SELECT` validator rejecting DML/DDL/transactions/writeable CTEs/locks/unsafe functions, plus AST literal normalization and SHA-256 structural fingerprinting.
- **Execution Plan Tree & Hotspot Scoring (`analyzer/execution_plan/`)**: Parses PostgreSQL `EXPLAIN (FORMAT JSON)` into positioned React Flow graphs, cost distributions, sort/join summaries, and documented hotspot scores.
- **Deterministic Rule Engine R1–R5 (`analyzer/optimizer/`)**:
  - `R1`: Selective sequential scan indexing opportunities (checks table size, selectivity, and existing indexes)
  - `R2`: Expensive sort operations and ordered index considerations
  - `R3`: Estimated vs. actual row cardinality mismatch (explicitly marks `insufficient_evidence` when runtime metrics are absent)
  - `R4`: Potentially inefficient nested-loop joins
  - `R5`: High shared buffer reads (explicitly marks `insufficient_evidence` when buffer metrics are absent)
- **Asynchronous Backend & Frontend Workspace**: FastAPI REST endpoints (`/connections`, `/queries/validate`, `/queries/analyze`, `/queries/jobs/{id}`, `/queries/{id}/plan`, `/queries/{id}/recommendations`), Celery worker with read-only connection enforcement, and React Workspace with Monaco Editor, React Flow node inspector, and filterable Recommendations UI.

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
   - Frontend: `http://localhost:5173`
   - Backend Health: `http://localhost:8000/api/v1/health/ready`
   - OpenAPI Docs: `http://localhost:8000/docs`

---

## Testing & Benchmarking Commands

- `make lint` — Run Ruff lint/format checks, Mypy (`backend/app`, `analyzer`), ESLint, and TypeScript (`tsc -b`)
- `make test` — Run `analyzer/tests`, `backend/tests` (with coverage), and `frontend` Vitest suite
- `make test-integration` — Run real PostgreSQL + Redis + Celery E2E integration tests against Docker Compose
- `.venv/bin/python infrastructure/scripts/benchmark_phase3.py` — Run Phase 3 analyzer micro-benchmarks against `querylens_demo`

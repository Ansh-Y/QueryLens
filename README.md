# QueryLens

**SQL Performance Analyzer & Database Optimization Platform**

QueryLens helps developers diagnose slow PostgreSQL queries by parsing SQL ASTs with `pglast`, executing controlled `EXPLAIN` plans asynchronously via Celery and Redis, visualizing execution trees with React Flow, and generating evidence-backed optimization recommendations.

> **Current Milestone:** Phase 0 & Phase 1 (Monorepo Foundation, Application & Controlled Demo Databases, Alembic Schema + RLS Policies, FastAPI + Celery Skeleton, React + TypeScript Shell, Docker Compose, and CI Workflows).

---

## Architecture

```
React + TypeScript SPA  ──▶  FastAPI API (/api/v1)  ──▶  PostgreSQL (querylens_app)
                                   │
                                   ▼
                              Redis Queue  ──▶  Celery Worker  ──▶  PostgreSQL (querylens_demo)
                                               (analyzer pkg)      (read-only role & timeouts)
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

## Technology Stack

- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS v4, TanStack Query, Zustand, React Router, Monaco Editor, React Flow, Recharts
- **Backend**: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, psycopg 3, Celery, Redis, Cryptography (Fernet)
- **Analysis Engine**: `pglast` (libpg_query), PostgreSQL `EXPLAIN (FORMAT JSON)`, custom DSA & deterministic rule engine
- **Testing & Quality**: Pytest, HTTPX, Vitest, React Testing Library, Playwright, Ruff, Mypy
- **Infrastructure**: Docker, Docker Compose, Nginx, GitHub Actions

---

## Quick Start (Docker Compose)

1. Copy the example environment file and generate secrets:
   ```bash
   cp .env.example .env
   ```
2. Start the full stack:
   ```bash
   docker compose up --build -d
   ```
3. Run database migrations (also executed automatically on backend container startup):
   ```bash
   docker compose exec backend alembic upgrade head
   ```
4. Verify endpoints:
   - Frontend: `http://localhost:5173` (or `http://localhost:80` via Nginx profile)
   - Backend Health: `http://localhost:8000/api/v1/health/ready`
   - OpenAPI Docs: `http://localhost:8000/docs`

---

## Local Development

See `Makefile` targets:
- `make setup-backend` — Create Python 3.12 virtual environment and install dependencies
- `make setup-frontend` — Install frontend npm dependencies
- `make up` — Start PostgreSQL (`querylens_app`, `querylens_demo`) and Redis via Docker Compose
- `make migrate` — Run Alembic migrations against `querylens_app`
- `make test` — Run backend, analyzer, and frontend unit test suites
- `make lint` — Run Ruff, Mypy, ESLint, and TypeScript checks

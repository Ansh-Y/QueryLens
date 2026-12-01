# QueryLens API Documentation

Base Path: `/api/v1`

OpenAPI interactive documentation is exposed in development at `/docs` and `/redoc` (schema at `/openapi.json`).

---

## Implemented Endpoints (Phase 1)

### Health & Readiness

#### `GET /health`
Root liveness probe for container orchestrators and load balancers.
- **200 OK**: `{"status": "ok", "service": "querylens-api", "version": "0.1.0"}`

#### `GET /api/v1/health`
Versioned API liveness check.
- **200 OK**: `{"status": "ok", "service": "querylens-api", "version": "0.1.0", "environment": "development"}`

#### `GET /api/v1/health/ready`
Dependency readiness probe verifying live connectivity to the Application PostgreSQL database (`SELECT 1`), Controlled Demo Target PostgreSQL database (`SELECT 1`), and Redis (`PING`).
- **200 OK** (all dependencies healthy) / **503 Service Unavailable** (degraded dependency):
```json
{
  "status": "ready",
  "checks": {
    "app_db": {"status": "up", "latency_ms": 1.42},
    "demo_db": {"status": "up", "latency_ms": 1.18},
    "redis": {"status": "up", "latency_ms": 0.65}
  }
}
```

---

## Planned Endpoints (Phases 2–5)

- **Authentication**: `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /users/me`
- **Workspaces**: `POST /workspaces`, `GET /workspaces`, `GET /workspaces/{id}`, `POST /workspaces/{id}/members`
- **Database Connections**: `POST /connections`, `GET /connections`, `POST /connections/{id}/test`, `DELETE /connections/{id}`
- **Query Analysis**: `POST /queries/validate`, `POST /queries/analyze`, `GET /queries/jobs/{id}`, `GET /queries/{id}/plan`, `GET /queries/{id}/recommendations`, `GET /queries/history`, `POST /queries/save`
- **Benchmarks**: `POST /benchmarks`, `GET /benchmarks/{id}`, `GET /benchmarks/{id}/compare`, `GET /benchmarks/history`

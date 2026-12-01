"""Unit tests for liveness and readiness endpoints."""

from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

from app.schemas.health import DependencyCheck, ReadinessChecks, ReadinessResponse


async def test_root_health_returns_ok(api_client: AsyncClient) -> None:
    response = await api_client.get("/health")
    assert response.status_code == 200
    assert "X-Request-ID" in response.headers
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "querylens-api"


async def test_api_v1_health_returns_ok(api_client: AsyncClient) -> None:
    response = await api_client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["version"] == "0.1.0"


async def test_api_v1_readiness_returns_200_when_dependencies_up(api_client: AsyncClient) -> None:
    healthy = ReadinessResponse(
        status="ready",
        service="querylens-api",
        version="0.1.0",
        checks=ReadinessChecks(
            app_db=DependencyCheck(status="up", latency_ms=1.2),
            demo_db=DependencyCheck(status="up", latency_ms=0.9),
            redis=DependencyCheck(status="up", latency_ms=0.5),
        ),
    )
    with patch("app.api.v1.health.check_readiness", new=AsyncMock(return_value=healthy)):
        response = await api_client.get("/api/v1/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["app_db"]["status"] == "up"
    assert body["checks"]["demo_db"]["status"] == "up"
    assert body["checks"]["redis"]["status"] == "up"


async def test_api_v1_readiness_returns_503_when_degraded(api_client: AsyncClient) -> None:
    degraded = ReadinessResponse(
        status="degraded",
        service="querylens-api",
        version="0.1.0",
        checks=ReadinessChecks(
            app_db=DependencyCheck(status="up", latency_ms=1.1),
            demo_db=DependencyCheck(status="down", latency_ms=5.4, detail="OperationalError"),
            redis=DependencyCheck(status="up", latency_ms=0.4),
        ),
    )
    with patch("app.api.v1.health.check_readiness", new=AsyncMock(return_value=degraded)):
        response = await api_client.get("/api/v1/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["demo_db"]["status"] == "down"

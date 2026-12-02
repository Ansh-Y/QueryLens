"""Health and dependency readiness endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings
from app.schemas.health import LivenessResponse, ReadinessResponse
from app.services.cache_service import get_cache_service
from app.services.health_service import check_readiness

router = APIRouter(tags=["health"])


@router.get("/health", response_model=LivenessResponse, summary="API Liveness")
async def api_liveness(settings: Settings = Depends(get_settings)) -> LivenessResponse:
    """Return service liveness metadata without hitting external dependencies."""
    return LivenessResponse(
        status="ok",
        service="querylens-api",
        version=settings.app_version,
        environment=settings.app_env,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_200_OK: {"description": "All core dependencies reachable"},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "One or more dependencies degraded"},
    },
    summary="Dependency Readiness",
)
async def api_readiness(settings: Settings = Depends(get_settings)) -> JSONResponse:
    """Check live connectivity to Application DB, Controlled Demo DB, and Redis."""
    report = await check_readiness(settings)
    http_status = (
        status.HTTP_200_OK if report.status == "ready" else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(status_code=http_status, content=report.model_dump())


@router.get("/health/cache", summary="Cache Hit/Miss Telemetry")
async def api_cache_metrics() -> dict[str, Any]:
    """Return L1 LRU and Redis L2 cache hit/miss, invalidation, and error counters."""
    return get_cache_service().get_metrics()

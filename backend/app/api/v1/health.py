"""Health, readiness, worker status, and protected telemetry endpoints."""

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from app.api.dependencies.auth import require_metrics_access
from app.core.config import Settings, get_settings
from app.schemas.health import LivenessResponse, ReadinessResponse
from app.services.cache_service import get_cache_service
from app.services.health_service import check_readiness
from app.services.metrics_service import get_metrics_registry
from app.workers.celery_app import celery_app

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


@router.get("/health/worker", summary="Celery Worker Health")
async def api_worker_health(settings: Settings = Depends(get_settings)) -> JSONResponse:
    """Report Celery worker status or explicit disabled state in free-demo mode."""
    snap = await get_metrics_registry().snapshot(settings)
    if not settings.uses_celery:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "disabled",
                "mode": settings.query_execution_mode,
                "workers": [],
                "metrics": snap["celery_worker"],
            },
        )

    try:
        replies = await asyncio.to_thread(celery_app.control.ping, timeout=1.0)
    except Exception:
        replies = []

    is_up = bool(replies)
    payload = {
        "status": "up" if is_up else "down",
        "mode": settings.query_execution_mode,
        "workers": [list(item.keys())[0] for item in replies if isinstance(item, dict) and item],
        "metrics": snap["celery_worker"],
    }
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_up else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload,
    )


@router.get(
    "/health/metrics",
    summary="Protected JSON Observability Snapshot",
    dependencies=[Depends(require_metrics_access)],
)
async def api_health_metrics(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Return authenticated HTTP latency, error-rate, DB pool, cache, and worker metrics."""
    return await get_metrics_registry().snapshot(settings)

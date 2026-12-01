"""Readiness probe checks verifying PostgreSQL (app + demo) and Redis connectivity."""

import asyncio
import logging
from time import perf_counter

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.database import async_app_engine, async_demo_engine
from app.core.redis_client import get_async_redis
from app.schemas.health import DependencyCheck, ReadinessChecks, ReadinessResponse

logger = logging.getLogger(__name__)


async def _check_postgres(engine: AsyncEngine, label: str) -> DependencyCheck:
    start = perf_counter()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        latency_ms = round((perf_counter() - start) * 1000.0, 2)
        return DependencyCheck(status="up", latency_ms=latency_ms)
    except Exception as exc:
        latency_ms = round((perf_counter() - start) * 1000.0, 2)
        logger.warning("Readiness check failed for %s: %s", label, type(exc).__name__)
        return DependencyCheck(status="down", latency_ms=latency_ms, detail=type(exc).__name__)


async def _check_redis() -> DependencyCheck:
    start = perf_counter()
    client = get_async_redis()
    try:
        pong = await client.ping()
        latency_ms = round((perf_counter() - start) * 1000.0, 2)
        if pong:
            return DependencyCheck(status="up", latency_ms=latency_ms)
        return DependencyCheck(status="down", latency_ms=latency_ms, detail="PING returned false")
    except Exception as exc:
        latency_ms = round((perf_counter() - start) * 1000.0, 2)
        logger.warning("Readiness check failed for redis: %s", type(exc).__name__)
        return DependencyCheck(status="down", latency_ms=latency_ms, detail=type(exc).__name__)
    finally:
        await client.aclose()


async def check_readiness(settings: Settings) -> ReadinessResponse:
    """Concurrently verify app DB, controlled demo target DB, and Redis."""
    app_db_check, demo_db_check, redis_check = await asyncio.gather(
        _check_postgres(async_app_engine, "app_db"),
        _check_postgres(async_demo_engine, "demo_db"),
        _check_redis(),
    )
    all_up = all(c.status == "up" for c in (app_db_check, demo_db_check, redis_check))
    return ReadinessResponse(
        status="ready" if all_up else "degraded",
        service="querylens-api",
        version=settings.app_version,
        checks=ReadinessChecks(
            app_db=app_db_check,
            demo_db=demo_db_check,
            redis=redis_check,
        ),
    )

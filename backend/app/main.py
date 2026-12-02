"""FastAPI application entrypoint for QueryLens."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from app.api.dependencies.auth import require_metrics_access
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.database import async_app_engine, async_demo_engine
from app.core.logging import configure_logging
from app.core.security import validate_production_settings
from app.middleware.request_id import RequestIDMiddleware
from app.middleware.security import (
    RequestSizeLimitMiddleware,
    apply_security_headers_middleware,
    observability_middleware,
)
from app.schemas.health import LivenessResponse
from app.services.metrics_service import get_metrics_registry
from app.services.query_service import shutdown_free_demo_executors


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Manage startup configuration and clean engine disposal on shutdown."""
    settings = get_settings()
    configure_logging(settings.log_level)
    validate_production_settings(settings)
    yield
    shutdown_free_demo_executors()
    await async_app_engine.dispose()
    await async_demo_engine.dispose()


def create_app() -> FastAPI:
    """Instantiate and configure the QueryLens FastAPI application."""
    settings = get_settings()
    show_docs = settings.expose_api_docs

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="SQL Performance Analyzer & Database Optimization Platform",
        openapi_url="/openapi.json" if show_docs else None,
        docs_url="/docs" if show_docs else None,
        redoc_url="/redoc" if show_docs else None,
        lifespan=lifespan,
    )

    application.add_middleware(RequestSizeLimitMiddleware)
    application.middleware("http")(apply_security_headers_middleware)
    application.middleware("http")(observability_middleware)
    application.add_middleware(RequestIDMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Workspace-Id",
            "Idempotency-Key",
            "X-Request-ID",
            "X-Requested-With",
        ],
        expose_headers=[
            "X-Request-ID",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
            "Retry-After",
        ],
    )

    @application.get("/health", response_model=LivenessResponse, tags=["health"])
    async def root_health(cfg: Settings = Depends(get_settings)) -> LivenessResponse:
        return LivenessResponse(
            status="ok",
            service="querylens-api",
            version=cfg.app_version,
            environment=cfg.app_env,
        )

    @application.get(
        "/metrics",
        tags=["health"],
        dependencies=[Depends(require_metrics_access)],
        include_in_schema=False,
    )
    async def prometheus_metrics(cfg: Settings = Depends(get_settings)) -> PlainTextResponse:
        body = await get_metrics_registry().render_prometheus(cfg)
        return PlainTextResponse(
            content=body,
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    application.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    return application


app = create_app()

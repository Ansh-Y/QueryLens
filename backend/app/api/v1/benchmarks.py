"""Benchmarking comparison API endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.rate_limit import rate_limit_api, require_workspace_role_with_heavy_limit
from app.api.dependencies.workspace import WorkspaceContext, require_header_workspace_role
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.rbac import Permissions
from app.schemas.benchmark import (
    BenchmarkCreateRequest,
    BenchmarkListResponse,
    BenchmarkRunResponse,
)
from app.services.benchmark_service import (
    create_benchmark_comparison,
    get_workspace_benchmark,
    list_workspace_benchmarks,
)

router = APIRouter(
    prefix="/benchmarks",
    tags=["benchmarks"],
    dependencies=[Depends(rate_limit_api("api"))],
)


@router.post(
    "",
    response_model=BenchmarkRunResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Benchmark Comparison",
)
async def create_benchmark(
    payload: BenchmarkCreateRequest,
    ctx: WorkspaceContext = Depends(
        require_workspace_role_with_heavy_limit(Permissions.BENCHMARKS_WRITE, bucket="benchmark")
    ),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> BenchmarkRunResponse:
    """Compare baseline and optimized queries (defaulting safely to planner-only EXPLAIN)."""
    return await create_benchmark_comparison(
        session,
        settings,
        payload,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
    )


@router.get(
    "",
    response_model=BenchmarkListResponse,
    summary="List Workspace Benchmarks",
)
async def list_benchmarks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.BENCHMARKS_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> BenchmarkListResponse:
    """List paginated benchmark comparisons isolated to the active workspace."""
    return await list_workspace_benchmarks(
        session,
        settings=settings,
        workspace_id=ctx.workspace_id,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{id}",
    response_model=BenchmarkRunResponse,
    summary="Get Benchmark Comparison",
)
async def get_benchmark(
    id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.BENCHMARKS_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> BenchmarkRunResponse:
    """Retrieve a single before/after benchmark comparison by UUID."""
    return await get_workspace_benchmark(
        session,
        id,
        settings=settings,
        workspace_id=ctx.workspace_id,
    )

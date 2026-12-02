"""SQL validation, async query analysis submission, job polling, plan, and recommendation APIs."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.rate_limit import rate_limit_api, require_workspace_role_with_heavy_limit
from app.api.dependencies.workspace import WorkspaceContext, require_header_workspace_role
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.rbac import Permissions
from app.schemas.query import (
    QueryAnalyzeRequest,
    QueryAnalyzeResponse,
    QueryHistoryResponse,
    QueryJobStatusResponse,
    QueryPlanResponse,
    QueryRecommendationsResponse,
    QueryValidateRequest,
    QueryValidateResponse,
    SQLAutocompleteResponse,
)
from app.services.autocomplete_service import get_autocomplete_suggestions
from app.services.query_service import (
    get_query_execution_plan,
    get_query_history,
    get_query_job_status,
    get_query_recommendations,
    submit_query_analysis,
    validate_sql_query_cached,
)

router = APIRouter(
    prefix="/queries",
    tags=["queries"],
    dependencies=[Depends(rate_limit_api("api"))],
)


@router.get(
    "/history",
    response_model=QueryHistoryResponse,
    summary="List Workspace Query History",
)
async def query_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: str | None = Query(default=None, alias="status"),
    fingerprint: str | None = Query(default=None, min_length=4, max_length=64),
    search: str | None = Query(default=None, max_length=200),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    sort_by: Literal["created_at", "execution_time_ms", "total_cost", "planning_time_ms"] = Query(
        default="created_at"
    ),
    sort_order: Literal["asc", "desc"] = Query(default="desc"),
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.QUERIES_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> QueryHistoryResponse:
    """List paginated workspace query history, Top-K slow queries, and latency spikes."""
    return await get_query_history(
        session,
        settings=settings,
        workspace_id=ctx.workspace_id,
        status_filter=status_filter,
        fingerprint=fingerprint,
        search=search,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/autocomplete",
    response_model=SQLAutocompleteResponse,
    summary="SQL Prefix Autocomplete",
)
async def autocomplete_sql(
    prefix: str = Query(default="", max_length=64),
    connection_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=15, ge=1, le=50),
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.QUERIES_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> SQLAutocompleteResponse:
    """Return workspace-isolated SQL keyword, table, and column prefix suggestions."""
    return await get_autocomplete_suggestions(
        session,
        settings,
        prefix=prefix,
        workspace_id=ctx.workspace_id,
        connection_id=connection_id,
        limit=limit,
    )


@router.post("/validate", response_model=QueryValidateResponse, summary="Validate SQL Query")
async def validate_query(
    payload: QueryValidateRequest,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.QUERIES_VALIDATE)),
    settings: Settings = Depends(get_settings),
) -> QueryValidateResponse:
    """Parse and validate a single read-only PostgreSQL SELECT query via pglast."""
    return await validate_sql_query_cached(payload.sql, settings, workspace_id=ctx.workspace_id)


@router.post(
    "/analyze",
    response_model=QueryAnalyzeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit SQL Analysis Job",
)
async def analyze_query(
    payload: QueryAnalyzeRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: WorkspaceContext = Depends(
        require_workspace_role_with_heavy_limit(Permissions.QUERIES_ANALYZE, bucket="analyze")
    ),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> QueryAnalyzeResponse:
    """Validate SQL, persist QueryRun, and enqueue Celery PostgreSQL EXPLAIN job."""
    return await submit_query_analysis(
        session,
        settings,
        payload,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        idempotency_key=idempotency_key,
    )


@router.get(
    "/jobs/{id}",
    response_model=QueryJobStatusResponse,
    summary="Get Query Analysis Job Status",
)
async def get_job_status(
    id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.QUERIES_READ)),
    session: AsyncSession = Depends(get_app_db),
) -> QueryJobStatusResponse:
    """Poll lifecycle state (queued, running, completed, failed, timed_out) of an analysis job."""
    return await get_query_job_status(session, id, workspace_id=ctx.workspace_id)


@router.get(
    "/{id}/plan",
    response_model=QueryPlanResponse,
    summary="Get Execution Plan",
)
async def get_query_plan(
    id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.QUERIES_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> QueryPlanResponse:
    """Return raw PostgreSQL EXPLAIN JSON and normalized React Flow tree for a completed run."""
    return await get_query_execution_plan(
        session,
        id,
        workspace_id=ctx.workspace_id,
        settings=settings,
    )


@router.get(
    "/{id}/recommendations",
    response_model=QueryRecommendationsResponse,
    summary="Get Optimization Recommendations",
)
async def get_recommendations(
    id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.QUERIES_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> QueryRecommendationsResponse:
    """Return persisted evidence-backed optimization recommendations for a query run."""
    return await get_query_recommendations(
        session,
        id,
        workspace_id=ctx.workspace_id,
        settings=settings,
    )

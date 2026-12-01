"""SQL validation, async query analysis submission, job polling, plan, and recommendation APIs."""

import uuid

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.schemas.query import (
    QueryAnalyzeRequest,
    QueryAnalyzeResponse,
    QueryJobStatusResponse,
    QueryPlanResponse,
    QueryRecommendationsResponse,
    QueryValidateRequest,
    QueryValidateResponse,
)
from app.services.query_service import (
    get_query_execution_plan,
    get_query_job_status,
    get_query_recommendations,
    submit_query_analysis,
    validate_sql_query,
)

router = APIRouter(prefix="/queries", tags=["queries"])


@router.post("/validate", response_model=QueryValidateResponse, summary="Validate SQL Query")
async def validate_query(
    payload: QueryValidateRequest,
    settings: Settings = Depends(get_settings),
) -> QueryValidateResponse:
    """Parse and validate a single read-only PostgreSQL SELECT query via pglast."""
    return validate_sql_query(payload.sql, settings)


@router.post(
    "/analyze",
    response_model=QueryAnalyzeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit SQL Analysis Job",
)
async def analyze_query(
    payload: QueryAnalyzeRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> QueryAnalyzeResponse:
    """Validate SQL, persist QueryRun, and enqueue Celery PostgreSQL EXPLAIN job."""
    return await submit_query_analysis(session, settings, payload, idempotency_key=idempotency_key)


@router.get(
    "/jobs/{id}",
    response_model=QueryJobStatusResponse,
    summary="Get Query Analysis Job Status",
)
async def get_job_status(
    id: uuid.UUID,
    x_workspace_id: uuid.UUID | None = Header(default=None, alias="X-Workspace-Id"),
    session: AsyncSession = Depends(get_app_db),
) -> QueryJobStatusResponse:
    """Poll lifecycle state (queued, running, completed, failed, timed_out) of an analysis job."""
    return await get_query_job_status(session, id, workspace_id=x_workspace_id)


@router.get(
    "/{id}/plan",
    response_model=QueryPlanResponse,
    summary="Get Execution Plan",
)
async def get_query_plan(
    id: uuid.UUID,
    x_workspace_id: uuid.UUID | None = Header(default=None, alias="X-Workspace-Id"),
    session: AsyncSession = Depends(get_app_db),
) -> QueryPlanResponse:
    """Return raw PostgreSQL EXPLAIN JSON and normalized React Flow tree for a completed run."""
    return await get_query_execution_plan(session, id, workspace_id=x_workspace_id)


@router.get(
    "/{id}/recommendations",
    response_model=QueryRecommendationsResponse,
    summary="Get Optimization Recommendations",
)
async def get_recommendations(
    id: uuid.UUID,
    x_workspace_id: uuid.UUID | None = Header(default=None, alias="X-Workspace-Id"),
    session: AsyncSession = Depends(get_app_db),
) -> QueryRecommendationsResponse:
    """Return persisted evidence-backed optimization recommendations for a query run."""
    return await get_query_recommendations(session, id, workspace_id=x_workspace_id)

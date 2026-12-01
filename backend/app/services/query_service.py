"""Service layer orchestrating SQL AST validation, job queuing, and plan retrieval."""

import logging
import uuid
from dataclasses import asdict

from analyzer.parser.sql_parser import SQLValidationResult, validate_sql
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import redact_sql_literals
from app.repositories.query_repo import (
    create_query_run,
    get_query_run_by_idempotency_key,
    get_query_run_with_plan,
)
from app.schemas.query import (
    QueryAnalyzeRequest,
    QueryAnalyzeResponse,
    QueryJobStatusResponse,
    QueryPlanResponse,
    QueryValidateResponse,
    SQLMetadataSchema,
    SQLValidationErrorSchema,
)
from app.services.connection_service import ConnectionValidationError, resolve_approved_connection
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def _to_metadata_schema(validation: SQLValidationResult) -> SQLMetadataSchema | None:
    if validation.metadata is None:
        return None
    return SQLMetadataSchema(**asdict(validation.metadata))


def _to_error_schemas(validation: SQLValidationResult) -> list[SQLValidationErrorSchema]:
    return [SQLValidationErrorSchema(**asdict(err)) for err in validation.errors]


def validate_sql_query(sql: str, settings: Settings) -> QueryValidateResponse:
    """Validate SQL syntax and read-only SELECT AST policy using pglast."""
    result = validate_sql(sql, max_length=settings.max_sql_length)
    return QueryValidateResponse(
        is_valid=result.is_valid,
        normalized_sql=result.normalized_sql,
        metadata=_to_metadata_schema(result),
        errors=_to_error_schemas(result),
    )


def dispatch_analysis_job(query_run_id: uuid.UUID) -> str:
    """Enqueue an asynchronous Celery task to execute PostgreSQL EXPLAIN."""
    async_result = celery_app.send_task(
        "querylens.queries.analyze",
        args=[str(query_run_id)],
    )
    return str(async_result.id)


async def submit_query_analysis(
    session: AsyncSession,
    settings: Settings,
    payload: QueryAnalyzeRequest,
    idempotency_key: str | None = None,
) -> QueryAnalyzeResponse:
    """Validate SQL, persist a QueryRun row, and enqueue a Celery analysis job."""
    validation = validate_sql(payload.sql, max_length=settings.max_sql_length)
    if not validation.is_valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "SQL validation failed.",
                "errors": [err.model_dump() for err in _to_error_schemas(validation)],
            },
        )

    try:
        connection = await resolve_approved_connection(session, settings, payload.connection_id)
    except ConnectionValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    effective_key = idempotency_key or payload.idempotency_key
    if effective_key:
        existing = await get_query_run_by_idempotency_key(
            session,
            workspace_id=connection.workspace_id,
            idempotency_key=effective_key,
        )
        if existing is not None:
            return QueryAnalyzeResponse(
                job_id=existing.id,
                query_run_id=existing.id,
                connection_id=existing.connection_id,
                status=existing.status,
                celery_task_id=existing.celery_task_id,
                metadata=_to_metadata_schema(validation),
            )

    query_run = await create_query_run(
        session,
        workspace_id=connection.workspace_id,
        connection_id=connection.id,
        raw_sql=payload.sql,
        normalized_sql=validation.normalized_sql,
        idempotency_key=effective_key,
    )

    try:
        task_id = dispatch_analysis_job(query_run.id)
    except Exception as exc:
        logger.exception(
            "Failed to enqueue query analysis task for run %s (sql=%s)",
            query_run.id,
            redact_sql_literals(payload.sql[:120]),
        )
        query_run.status = "failed"
        query_run.error_message = (
            f"Failed to enqueue background analysis task: {type(exc).__name__}"
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis worker queue is temporarily unavailable.",
        ) from exc

    query_run.celery_task_id = task_id
    await session.commit()
    await session.refresh(query_run)

    return QueryAnalyzeResponse(
        job_id=query_run.id,
        query_run_id=query_run.id,
        connection_id=query_run.connection_id,
        status=query_run.status,
        celery_task_id=query_run.celery_task_id,
        metadata=_to_metadata_schema(validation),
    )


async def get_query_job_status(
    session: AsyncSession,
    job_id: uuid.UUID,
) -> QueryJobStatusResponse:
    """Retrieve lifecycle status and summary metrics for a submitted query analysis job."""
    query_run = await get_query_run_with_plan(session, job_id)
    if query_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query analysis job not found.",
        )
    return QueryJobStatusResponse(
        job_id=query_run.id,
        query_run_id=query_run.id,
        connection_id=query_run.connection_id,
        status=query_run.status,
        celery_task_id=query_run.celery_task_id,
        explain_mode=query_run.explain_mode,
        planning_time_ms=query_run.planning_time_ms,
        total_cost=query_run.total_cost,
        error_message=query_run.error_message,
        started_at=query_run.started_at,
        completed_at=query_run.completed_at,
        created_at=query_run.created_at,
        has_plan=query_run.plan is not None,
    )


async def get_query_execution_plan(
    session: AsyncSession,
    query_run_id: uuid.UUID,
) -> QueryPlanResponse:
    """Retrieve the persisted PostgreSQL JSON plan and normalized tree for a QueryRun."""
    query_run = await get_query_run_with_plan(session, query_run_id)
    if query_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query run not found.",
        )

    if query_run.plan is None:
        if query_run.status in {"pending", "queued", "running"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Execution plan is not ready yet (current status: {query_run.status}).",
            )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=query_run.error_message or "Query analysis failed before generating a plan.",
        )

    plan = query_run.plan
    return QueryPlanResponse(
        query_run_id=query_run.id,
        connection_id=query_run.connection_id,
        status=query_run.status,
        raw_sql=query_run.raw_sql,
        normalized_sql=query_run.normalized_sql,
        planning_time_ms=query_run.planning_time_ms,
        total_cost=query_run.total_cost,
        node_count=plan.node_count,
        max_depth=plan.max_depth,
        has_seq_scan=plan.has_seq_scan,
        has_index_scan=plan.has_index_scan,
        has_nested_loop=plan.has_nested_loop,
        has_sort=plan.has_sort,
        raw_plan_json=plan.raw_plan_json,
        normalized_tree_json=plan.normalized_tree_json,
    )

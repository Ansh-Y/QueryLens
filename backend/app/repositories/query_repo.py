"""Data-access repository for QueryRun, QueryPlan, and Recommendation records."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.query_run import QueryRun


async def get_query_run_by_idempotency_key(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    idempotency_key: str,
) -> QueryRun | None:
    """Return an existing QueryRun matching a workspace-scoped idempotency key."""
    result = await session.scalars(
        select(QueryRun).where(
            QueryRun.workspace_id == workspace_id,
            QueryRun.idempotency_key == idempotency_key,
        )
    )
    return result.first()


async def create_query_run(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    connection_id: uuid.UUID,
    raw_sql: str,
    normalized_sql: str | None,
    sql_fingerprint: str | None,
    idempotency_key: str | None,
) -> QueryRun:
    """Create and persist a new queued QueryRun row."""
    query_run = QueryRun(
        workspace_id=workspace_id,
        connection_id=connection_id,
        raw_sql=raw_sql,
        normalized_sql=normalized_sql,
        sql_fingerprint=sql_fingerprint,
        statement_type="SELECT",
        explain_mode="explain",
        status="queued",
        idempotency_key=idempotency_key,
    )
    session.add(query_run)
    await session.commit()
    await session.refresh(query_run)
    return query_run


async def get_query_run_with_plan(
    session: AsyncSession,
    query_run_id: uuid.UUID,
) -> QueryRun | None:
    """Fetch a QueryRun along with its optional one-to-one QueryPlan."""
    result = await session.scalars(
        select(QueryRun).options(selectinload(QueryRun.plan)).where(QueryRun.id == query_run_id)
    )
    return result.first()


async def get_query_run_with_details(
    session: AsyncSession,
    query_run_id: uuid.UUID,
) -> QueryRun | None:
    """Fetch a QueryRun with both its QueryPlan and Recommendation rows."""
    result = await session.scalars(
        select(QueryRun)
        .options(
            selectinload(QueryRun.plan),
            selectinload(QueryRun.recommendations),
        )
        .where(QueryRun.id == query_run_id)
    )
    return result.first()

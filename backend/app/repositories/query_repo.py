"""Data-access repository for QueryRun, QueryPlan, and Recommendation records."""

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.connection import DBConnection
from app.models.query_plan import QueryPlan
from app.models.query_run import QueryRun
from app.models.recommendation import Recommendation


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
    user_id: uuid.UUID | None = None,
    raw_sql: str,
    normalized_sql: str | None,
    sql_fingerprint: str | None,
    idempotency_key: str | None,
) -> QueryRun:
    """Create and persist a new queued QueryRun row."""
    query_run = QueryRun(
        workspace_id=workspace_id,
        connection_id=connection_id,
        user_id=user_id,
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


async def list_query_history_rows(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    status_filter: str | None = None,
    fingerprint: str | None = None,
    search: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sort_by: Literal[
        "created_at", "execution_time_ms", "total_cost", "planning_time_ms"
    ] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[QueryRun, str, int, bool]], int]:
    """Query paginated QueryRun history strictly isolated by workspace."""
    filters = [QueryRun.workspace_id == workspace_id]
    if status_filter:
        filters.append(QueryRun.status == status_filter)
    if fingerprint:
        fp_clean = fingerprint.strip().lower()
        if len(fp_clean) == 64:
            filters.append(QueryRun.sql_fingerprint == fp_clean)
        else:
            filters.append(QueryRun.sql_fingerprint.ilike(f"{fp_clean}%"))
    if search and search.strip():
        pat = f"%{search.strip()}%"
        filters.append(
            or_(
                QueryRun.normalized_sql.ilike(pat),
                QueryRun.raw_sql.ilike(pat),
                QueryRun.sql_fingerprint.ilike(pat),
            )
        )
    if date_from is not None:
        filters.append(QueryRun.created_at >= date_from)
    if date_to is not None:
        filters.append(QueryRun.created_at <= date_to)

    count_stmt = select(func.count(QueryRun.id)).where(*filters)
    total_count = int((await session.execute(count_stmt)).scalar() or 0)

    rec_count_subq = (
        select(
            Recommendation.query_run_id.label("run_id"),
            func.count(Recommendation.id).label("rec_count"),
        )
        .where(Recommendation.workspace_id == workspace_id)
        .group_by(Recommendation.query_run_id)
        .subquery()
    )

    plan_exists_subq = (
        select(QueryPlan.query_run_id.label("plan_run_id"))
        .where(QueryPlan.workspace_id == workspace_id)
        .subquery()
    )

    sort_col_map = {
        "created_at": QueryRun.created_at,
        "execution_time_ms": func.coalesce(QueryRun.execution_time_ms, -1.0),
        "total_cost": func.coalesce(QueryRun.total_cost, -1.0),
        "planning_time_ms": func.coalesce(QueryRun.planning_time_ms, -1.0),
    }
    sort_col = sort_col_map[sort_by]
    primary_order = sort_col.asc() if sort_order == "asc" else sort_col.desc()

    stmt = (
        select(
            QueryRun,
            DBConnection.name,
            func.coalesce(rec_count_subq.c.rec_count, 0),
            plan_exists_subq.c.plan_run_id.is_not(None),
        )
        .join(DBConnection, DBConnection.id == QueryRun.connection_id)
        .outerjoin(rec_count_subq, rec_count_subq.c.run_id == QueryRun.id)
        .outerjoin(plan_exists_subq, plan_exists_subq.c.plan_run_id == QueryRun.id)
        .where(*filters)
        .order_by(primary_order, QueryRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await session.execute(stmt)).all()
    parsed_rows: list[tuple[QueryRun, str, int, bool]] = [
        (row[0], str(row[1]), int(row[2] or 0), bool(row[3])) for row in rows
    ]
    return parsed_rows, total_count


async def list_workspace_completed_runs_for_telemetry(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    limit: int = 500,
) -> list[QueryRun]:
    """Fetch recent completed workspace QueryRun rows chronologically for telemetry."""
    res = await session.scalars(
        select(QueryRun)
        .where(
            QueryRun.workspace_id == workspace_id,
            QueryRun.status == "completed",
        )
        .order_by(QueryRun.created_at.asc())
        .limit(limit)
    )
    return list(res.all())

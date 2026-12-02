"""Data-access repository for BenchmarkRun persistence and queries."""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.benchmark import BenchmarkRun


async def create_benchmark_run(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    connection_id: uuid.UUID,
    baseline_query_run_id: uuid.UUID,
    optimized_query_run_id: uuid.UUID | None,
    created_by: uuid.UUID | None,
    name: str,
    notes: str | None,
    status_value: str,
    baseline_metrics_json: dict[str, Any] | None,
    optimized_metrics_json: dict[str, Any] | None,
    delta_summary_json: dict[str, Any] | None,
) -> BenchmarkRun:
    """Persist a new BenchmarkRun record cleanly."""
    record = BenchmarkRun(
        workspace_id=workspace_id,
        connection_id=connection_id,
        baseline_query_run_id=baseline_query_run_id,
        optimized_query_run_id=optimized_query_run_id,
        created_by=created_by,
        name=name.strip(),
        notes=notes.strip() if notes else None,
        status=status_value,
        baseline_metrics_json=baseline_metrics_json,
        optimized_metrics_json=optimized_metrics_json,
        delta_summary_json=delta_summary_json,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record


async def get_benchmark_run_by_id(
    session: AsyncSession,
    benchmark_id: uuid.UUID,
) -> BenchmarkRun | None:
    """Fetch a single BenchmarkRun by UUID."""
    res = await session.scalars(select(BenchmarkRun).where(BenchmarkRun.id == benchmark_id))
    return res.first()


async def list_benchmark_runs(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[BenchmarkRun], int]:
    """List paginated BenchmarkRun records isolated strictly to `workspace_id`."""
    count_stmt = select(func.count(BenchmarkRun.id)).where(
        BenchmarkRun.workspace_id == workspace_id
    )
    total_count = int((await session.execute(count_stmt)).scalar() or 0)

    stmt = (
        select(BenchmarkRun)
        .where(BenchmarkRun.workspace_id == workspace_id)
        .order_by(BenchmarkRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = await session.scalars(stmt)
    return list(rows.all()), total_count

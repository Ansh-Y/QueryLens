"""BenchmarkRun ORM model for before/after SQL performance comparisons."""

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.workspace import Workspace


class BenchmarkRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Before/after performance comparison pairing baseline and optimized query runs."""

    __tablename__ = "benchmark_runs"
    __table_args__ = (
        Index("ix_benchmark_runs_workspace_created", "workspace_id", "created_at"),
        Index("ix_benchmark_runs_baseline_run", "baseline_query_run_id"),
        Index("ix_benchmark_runs_optimized_run", "optimized_query_run_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("db_connections.id", ondelete="CASCADE"),
        nullable=False,
    )
    baseline_query_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("query_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    optimized_query_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("query_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    baseline_metrics_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    optimized_metrics_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    delta_summary_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="benchmark_runs")

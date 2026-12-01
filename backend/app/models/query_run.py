"""QueryRun ORM model tracking SQL analysis submissions and metrics."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.connection import DBConnection
    from app.models.query_plan import QueryPlan
    from app.models.recommendation import Recommendation
    from app.models.workspace import Workspace


class QueryRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Represents a single SQL analysis job and its PostgreSQL execution summary."""

    __tablename__ = "query_runs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "idempotency_key",
            name="uq_query_runs_workspace_idempotency",
        ),
        Index("ix_query_runs_workspace_created", "workspace_id", "created_at"),
        Index(
            "ix_query_runs_workspace_fp_created",
            "workspace_id",
            "sql_fingerprint",
            "created_at",
        ),
        Index("ix_query_runs_workspace_exec_time", "workspace_id", "execution_time_ms"),
        Index("ix_query_runs_connection_status", "connection_id", "status"),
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
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    raw_sql: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    sql_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    statement_type: Mapped[str] = mapped_column(String(32), nullable=False, default="SELECT")
    explain_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="explain")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    celery_task_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)

    planning_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    execution_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_rows: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shared_hit_blocks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shared_read_blocks: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="query_runs")
    connection: Mapped["DBConnection"] = relationship(back_populates="query_runs")
    plan: Mapped["QueryPlan | None"] = relationship(
        back_populates="query_run",
        uselist=False,
        cascade="all, delete-orphan",
    )
    recommendations: Mapped[list["Recommendation"]] = relationship(
        back_populates="query_run",
        cascade="all, delete-orphan",
    )

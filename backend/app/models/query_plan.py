"""QueryPlan ORM model storing raw PostgreSQL JSON plans and normalized trees."""

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Index, Integer
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.query_run import QueryRun


class QueryPlan(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One-to-one execution plan record associated with a QueryRun."""

    __tablename__ = "query_plans"
    __table_args__ = (
        Index("ix_query_plans_workspace_run", "workspace_id", "query_run_id"),
        Index("ix_query_plans_raw_plan_gin", "raw_plan_json", postgresql_using="gin"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    query_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("query_runs.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    raw_plan_json: Mapped[dict[str, Any] | list[Any]] = mapped_column(JSONB, nullable=False)
    normalized_tree_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    node_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    has_seq_scan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_index_scan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_nested_loop: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_sort: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    query_run: Mapped["QueryRun"] = relationship(back_populates="plan")

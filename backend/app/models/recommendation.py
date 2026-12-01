"""Recommendation ORM model storing evidence-backed optimization findings."""

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import Float, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.query_run import QueryRun


class Recommendation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Deterministic optimization rule finding attached to a QueryRun."""

    __tablename__ = "recommendations"
    __table_args__ = (
        Index("ix_recommendations_run_severity", "query_run_id", "severity"),
        Index("ix_recommendations_workspace_rule", "workspace_id", "rule_id", "created_at"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    query_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("query_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    rule_id: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    suggested_optimization: Mapped[str] = mapped_column(Text, nullable=False)
    trade_offs: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)

    query_run: Mapped["QueryRun"] = relationship(back_populates="recommendations")

"""Target database connection ORM model (with encrypted password storage)."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.query_run import QueryRun
    from app.models.workspace import Workspace


class DBConnection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Allowlisted target PostgreSQL connection configuration scoped to a workspace."""

    __tablename__ = "db_connections"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_db_connections_workspace_name"),
        Index("ix_db_connections_workspace_active", "workspace_id", "is_active"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    engine: Mapped[str] = mapped_column(String(32), nullable=False, default="postgresql")
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=5432)
    database_name: Mapped[str] = mapped_column(String(120), nullable=False)
    username: Mapped[str] = mapped_column(String(120), nullable=False)
    encrypted_password: Mapped[str] = mapped_column(Text, nullable=False)
    ssl_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="prefer")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_explain_analyze: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    workspace: Mapped["Workspace"] = relationship(back_populates="connections")
    query_runs: Mapped[list["QueryRun"]] = relationship(
        back_populates="connection",
        cascade="all, delete-orphan",
    )

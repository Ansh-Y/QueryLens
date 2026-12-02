"""Database engines and session factories for the Application DB and Controlled Demo DB."""

import uuid
from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def _psycopg_connect_args(sslmode: str | None) -> dict[str, object]:
    args: dict[str, object] = {"connect_timeout": 10}
    if sslmode and sslmode.strip():
        args["sslmode"] = sslmode.strip()
    return args


def build_async_app_engine(settings: Settings) -> AsyncEngine:
    """Create the async SQLAlchemy engine for runtime API DB access (enforces RLS)."""
    return create_async_engine(
        settings.app_runtime_database_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle=settings.db_pool_recycle,
        pool_timeout=settings.db_pool_timeout,
        connect_args=_psycopg_connect_args(settings.app_db_sslmode),
    )


def build_sync_app_engine(settings: Settings) -> Engine:
    """Create the sync SQLAlchemy engine for runtime Celery worker DB access (enforces RLS)."""
    return create_engine(
        settings.app_runtime_database_url,
        pool_pre_ping=True,
        pool_size=max(2, min(settings.db_pool_size, 10)),
        max_overflow=max(2, min(settings.db_max_overflow, 10)),
        pool_recycle=settings.db_pool_recycle,
        pool_timeout=settings.db_pool_timeout,
        connect_args=_psycopg_connect_args(settings.app_db_sslmode),
    )


def build_async_demo_engine(settings: Settings) -> AsyncEngine:
    """Create a read-only async engine for Controlled Demo DB readiness checks."""
    return create_async_engine(
        settings.demo_database_url,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=2,
        pool_recycle=settings.db_pool_recycle,
        pool_timeout=settings.db_pool_timeout,
        connect_args=_psycopg_connect_args(settings.demo_db_sslmode),
    )


_settings = get_settings()
async_app_engine = build_async_app_engine(_settings)
sync_app_engine = build_sync_app_engine(_settings)
async_demo_engine = build_async_demo_engine(_settings)

AsyncAppSessionLocal = async_sessionmaker(
    bind=async_app_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

SyncAppSessionLocal = sessionmaker(
    bind=sync_app_engine,
    class_=Session,
    expire_on_commit=False,
)


@event.listens_for(Session, "after_begin")
def _set_workspace_rls_on_begin(session: Session, _transaction: object, connection: object) -> None:
    """Apply transaction-local PostgreSQL RLS workspace GUC whenever a transaction begins."""
    ws_id = session.info.get("workspace_id")
    if ws_id is None:
        return
    connection.execute(  # type: ignore[attr-defined]
        text("SELECT set_config('app.current_workspace_id', :ws_id, true)"),
        {"ws_id": str(ws_id)},
    )


async def set_async_workspace_context(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    """Bind workspace RLS context to an async session for current and subsequent transactions."""
    if isinstance(getattr(session, "info", None), dict):
        session.info["workspace_id"] = str(workspace_id)
    if isinstance(session, AsyncSession) and session.in_transaction():
        await session.execute(
            text("SELECT set_config('app.current_workspace_id', :ws_id, true)").bindparams(
                ws_id=str(workspace_id)
            )
        )


def set_sync_workspace_context(session: Session, workspace_id: uuid.UUID) -> None:
    """Bind workspace RLS context to a sync session for current and subsequent transactions."""
    if isinstance(getattr(session, "info", None), dict):
        session.info["workspace_id"] = str(workspace_id)
    if isinstance(session, Session) and session.in_transaction():
        session.execute(
            text("SELECT set_config('app.current_workspace_id', :ws_id, true)").bindparams(
                ws_id=str(workspace_id)
            )
        )


async def get_app_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async session for the Application DB."""
    async with AsyncAppSessionLocal() as session:
        try:
            yield session
        finally:
            if isinstance(getattr(session, "info", None), dict):
                session.info.pop("workspace_id", None)


@contextmanager
def get_sync_app_session() -> Generator[Session, None, None]:
    """Context manager yielding a synchronous session for Celery worker tasks."""
    session = SyncAppSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        if isinstance(getattr(session, "info", None), dict):
            session.info.pop("workspace_id", None)
        session.close()

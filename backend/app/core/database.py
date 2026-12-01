"""Database engines and session factories for the Application DB and Controlled Demo DB."""

from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def build_async_app_engine(settings: Settings) -> AsyncEngine:
    """Create the async SQLAlchemy engine for the control-plane Application DB."""
    return create_async_engine(
        settings.app_database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )


def build_sync_app_engine(settings: Settings) -> Engine:
    """Create the sync SQLAlchemy engine for Alembic migrations and Celery workers."""
    return create_engine(
        settings.app_database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


def build_async_demo_engine(settings: Settings) -> AsyncEngine:
    """Create a read-only async engine for Controlled Demo DB readiness checks."""
    return create_async_engine(
        settings.demo_database_url,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=2,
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


async def get_app_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async session for the Application DB."""
    async with AsyncAppSessionLocal() as session:
        yield session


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
        session.close()

"""Data-access repository for workspaces and allowlisted target DB connections."""

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.connection import DBConnection
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember

DEFAULT_DEMO_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
DEFAULT_DEMO_WORKSPACE_ID = uuid.UUID("00000000-0000-4000-8000-000000000002")
DEFAULT_DEMO_CONNECTION_ID = uuid.UUID("00000000-0000-4000-8000-000000000003")


async def ensure_default_demo_connection(
    session: AsyncSession,
    *,
    host: str,
    port: int,
    database_name: str,
    username: str,
    encrypted_password: str,
) -> DBConnection:
    """Idempotently provision the default workspace and controlled demo DB connection."""
    existing_res = await session.scalars(
        select(DBConnection).where(DBConnection.id == DEFAULT_DEMO_CONNECTION_ID)
    )
    existing = existing_res.first()
    if existing is not None:
        changed = False
        if existing.host != host:
            existing.host = host
            changed = True
        if existing.port != port:
            existing.port = port
            changed = True
        if existing.database_name != database_name:
            existing.database_name = database_name
            changed = True
        if existing.username != username:
            existing.username = username
            changed = True
        if changed:
            existing.encrypted_password = encrypted_password
            await session.commit()
            await session.refresh(existing)
        return existing

    await session.execute(
        pg_insert(User)
        .values(
            id=DEFAULT_DEMO_USER_ID,
            email="system-demo@querylens.local",
            full_name="QueryLens Demo Workspace Owner",
            hashed_password=hash_password(uuid.uuid4().hex),
            is_active=True,
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )

    await session.execute(
        pg_insert(Workspace)
        .values(
            id=DEFAULT_DEMO_WORKSPACE_ID,
            name="Default Demo Workspace",
            slug="default-demo",
            owner_id=DEFAULT_DEMO_USER_ID,
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )

    await session.execute(
        pg_insert(WorkspaceMember)
        .values(
            workspace_id=DEFAULT_DEMO_WORKSPACE_ID,
            user_id=DEFAULT_DEMO_USER_ID,
            role="owner",
        )
        .on_conflict_do_nothing(constraint="uq_workspace_members_workspace_user")
    )

    await session.execute(
        pg_insert(DBConnection)
        .values(
            id=DEFAULT_DEMO_CONNECTION_ID,
            workspace_id=DEFAULT_DEMO_WORKSPACE_ID,
            name="Controlled Demo DB (querylens_demo)",
            engine="postgresql",
            host=host,
            port=port,
            database_name=database_name,
            username=username,
            encrypted_password=encrypted_password,
            ssl_mode="prefer",
            is_demo=True,
            allow_explain_analyze=False,
            is_active=True,
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )

    await session.commit()
    conn_res = await session.scalars(
        select(DBConnection).where(DBConnection.id == DEFAULT_DEMO_CONNECTION_ID)
    )
    connection = conn_res.first()
    assert connection is not None
    return connection


async def ensure_workspace_demo_connection(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    host: str,
    port: int,
    database_name: str,
    username: str,
    encrypted_password: str,
    ssl_mode: str = "prefer",
    commit: bool = True,
) -> DBConnection:
    """Idempotently provision an isolated controlled demo connection for `workspace_id`."""
    existing_res = await session.scalars(
        select(DBConnection)
        .where(
            DBConnection.workspace_id == workspace_id,
            DBConnection.is_demo.is_(True),
            DBConnection.is_active.is_(True),
        )
        .order_by(DBConnection.created_at.asc())
    )
    existing = existing_res.first()
    if existing is not None:
        changed = False
        if existing.host != host:
            existing.host = host
            changed = True
        if existing.port != port:
            existing.port = port
            changed = True
        if existing.database_name != database_name:
            existing.database_name = database_name
            changed = True
        if existing.username != username:
            existing.username = username
            changed = True
        if existing.ssl_mode != ssl_mode:
            existing.ssl_mode = ssl_mode
            changed = True
        if changed:
            existing.encrypted_password = encrypted_password
            if commit:
                await session.commit()
                await session.refresh(existing)
            else:
                await session.flush()
        return existing

    conn = DBConnection(
        workspace_id=workspace_id,
        name="Controlled Demo DB (querylens_demo)",
        engine="postgresql",
        host=host,
        port=port,
        database_name=database_name,
        username=username,
        encrypted_password=encrypted_password,
        ssl_mode=ssl_mode,
        is_demo=True,
        allow_explain_analyze=False,
        is_active=True,
    )
    session.add(conn)
    if commit:
        await session.commit()
        await session.refresh(conn)
    else:
        await session.flush()
    return conn


async def list_active_connections(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID | None = None,
) -> list[DBConnection]:
    """Return active target connections scoped to `workspace_id`."""
    stmt = select(DBConnection).where(DBConnection.is_active.is_(True))
    if workspace_id is not None:
        stmt = stmt.where(DBConnection.workspace_id == workspace_id)
    result = await session.scalars(
        stmt.order_by(DBConnection.is_demo.desc(), DBConnection.name.asc())
    )
    return list(result.all())


async def get_connection_by_id(
    session: AsyncSession,
    connection_id: uuid.UUID,
) -> DBConnection | None:
    """Fetch an active target connection by UUID."""
    result = await session.scalars(
        select(DBConnection).where(
            DBConnection.id == connection_id,
            DBConnection.is_active.is_(True),
        )
    )
    return result.first()

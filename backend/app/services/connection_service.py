"""Business logic for allowlisted workspace-isolated target database connections."""

import time
import uuid
from datetime import UTC, datetime

import psycopg
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import CredentialCipher, CredentialEncryptionError
from app.models.connection import DBConnection
from app.repositories.connection_repo import (
    ensure_workspace_demo_connection,
    get_connection_by_id,
    list_active_connections,
)
from app.schemas.connection import ConnectionSummaryResponse


class ConnectionValidationError(Exception):
    """Raised when a target connection is missing, inactive, or not allowlisted."""

    def __init__(self, message: str, status_code: int = 404) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def build_demo_connection_model(
    workspace_id: uuid.UUID,
    settings: Settings,
) -> DBConnection | None:
    """Build an unsaved encrypted DBConnection entity from `settings`, or None if unconfigured."""
    spec = settings.resolved_demo_connection
    key = (settings.credential_encryption_key or "").strip()
    if not spec.password or not key or "replace-with" in key.lower():
        return None
    encrypted_pw = CredentialCipher(key).encrypt(spec.password)
    return DBConnection(
        workspace_id=workspace_id,
        name="Controlled Demo DB (querylens_demo)",
        engine="postgresql",
        host=spec.host,
        port=spec.port,
        database_name=spec.database_name,
        username=spec.username,
        encrypted_password=encrypted_pw,
        ssl_mode=spec.ssl_mode,
        is_demo=True,
        allow_explain_analyze=False,
        is_active=True,
    )


async def ensure_demo_connection(
    session: AsyncSession,
    settings: Settings,
    *,
    workspace_id: uuid.UUID,
    commit: bool = True,
) -> DBConnection:
    """Ensure `workspace_id` has its own controlled demo PostgreSQL connection."""
    spec = settings.resolved_demo_connection
    cipher = CredentialCipher(settings.credential_encryption_key)
    encrypted_pw = cipher.encrypt(spec.password)
    return await ensure_workspace_demo_connection(
        session,
        workspace_id=workspace_id,
        host=spec.host,
        port=spec.port,
        database_name=spec.database_name,
        username=spec.username,
        encrypted_password=encrypted_pw,
        ssl_mode=spec.ssl_mode,
        commit=commit,
    )


async def list_workspace_connections(
    session: AsyncSession,
    settings: Settings,
    *,
    workspace_id: uuid.UUID,
) -> list[ConnectionSummaryResponse]:
    """Ensure the workspace demo connection is provisioned and return safe summaries."""
    await ensure_demo_connection(session, settings, workspace_id=workspace_id)
    connections = await list_active_connections(session, workspace_id=workspace_id)
    return [
        ConnectionSummaryResponse(
            id=conn.id,
            workspace_id=conn.workspace_id,
            name=conn.name,
            engine=conn.engine,
            host=conn.host,
            port=conn.port,
            database_name=conn.database_name,
            is_demo=conn.is_demo,
            allow_explain_analyze=conn.allow_explain_analyze,
            is_active=conn.is_active,
        )
        for conn in connections
    ]


async def resolve_approved_connection(
    session: AsyncSession,
    settings: Settings,
    connection_id: uuid.UUID | None,
    *,
    workspace_id: uuid.UUID,
) -> DBConnection:
    """Resolve and validate an allowlisted workspace-owned demo database connection."""
    if connection_id is None:
        conn = await ensure_demo_connection(session, settings, workspace_id=workspace_id)
    else:
        found = await get_connection_by_id(session, connection_id)
        if found is None:
            raise ConnectionValidationError("Database connection not found or inactive.", 404)
        if found.workspace_id != workspace_id:
            raise ConnectionValidationError(
                "Access denied: database connection belongs to another workspace.",
                403,
            )
        conn = found

    if not conn.is_demo:
        raise ConnectionValidationError(
            "Only the controlled demo database is permitted for analysis.",
            403,
        )
    if conn.host.lower() not in settings.allowed_target_hosts_set:
        raise ConnectionValidationError(
            f"Target host '{conn.host}' is not in ALLOWED_TARGET_HOSTS.",
            403,
        )
    return conn


async def test_workspace_connection_health(
    session: AsyncSession,
    settings: Settings,
    connection_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
) -> dict[str, object]:
    """Verify read-only connectivity against an allowlisted workspace demo connection."""
    conn = await resolve_approved_connection(
        session,
        settings,
        connection_id,
        workspace_id=workspace_id,
    )
    if conn.username != settings.resolved_demo_connection.username:
        raise ConnectionValidationError(
            "Target database connections must use the dedicated read-only PostgreSQL role.",
            403,
        )
    try:
        password = CredentialCipher(settings.credential_encryption_key).decrypt(
            conn.encrypted_password
        )
    except CredentialEncryptionError as exc:
        raise ConnectionValidationError(str(exc), 500) from exc

    start = time.perf_counter()
    try:
        async with (
            await psycopg.AsyncConnection.connect(
                host=conn.host,
                port=conn.port,
                dbname=conn.database_name,
                user=conn.username,
                password=password,
                sslmode=conn.ssl_mode,
                connect_timeout=3,
                autocommit=False,
            ) as pg_conn,
            pg_conn.transaction(),
            pg_conn.cursor() as cursor,
        ):
            await cursor.execute("SET LOCAL TRANSACTION READ ONLY")
            await cursor.execute("SELECT 1")
            await cursor.fetchone()
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        conn.last_tested_at = datetime.now(UTC)
        conn.last_test_status = "healthy"
        await session.commit()
        return {
            "connection_id": str(conn.id),
            "status": "healthy",
            "latency_ms": latency_ms,
            "tested_at": conn.last_tested_at.isoformat(),
        }
    except psycopg.Error as exc:
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        conn.last_tested_at = datetime.now(UTC)
        conn.last_test_status = "unreachable"
        await session.commit()
        return {
            "connection_id": str(conn.id),
            "status": "unreachable",
            "latency_ms": latency_ms,
            "tested_at": conn.last_tested_at.isoformat(),
            "detail": type(exc).__name__,
        }

"""Business logic for allowlisted target database connections."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import CredentialCipher
from app.models.connection import DBConnection
from app.repositories.connection_repo import (
    ensure_default_demo_connection,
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


async def ensure_demo_connection(session: AsyncSession, settings: Settings) -> DBConnection:
    """Ensure the controlled demo PostgreSQL connection exists with encrypted credentials."""
    cipher = CredentialCipher(settings.credential_encryption_key)
    encrypted_pw = cipher.encrypt(settings.demo_db_readonly_password)
    return await ensure_default_demo_connection(
        session,
        host=settings.demo_db_host,
        port=settings.demo_db_port,
        database_name=settings.demo_db_name,
        username=settings.demo_db_readonly_user,
        encrypted_password=encrypted_pw,
    )


async def list_workspace_connections(
    session: AsyncSession,
    settings: Settings,
) -> list[ConnectionSummaryResponse]:
    """Ensure the default demo connection is provisioned and return safe summaries."""
    await ensure_demo_connection(session, settings)
    connections = await list_active_connections(session)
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
) -> DBConnection:
    """Resolve and validate an allowlisted controlled demo database connection."""
    if connection_id is None:
        conn = await ensure_demo_connection(session, settings)
    else:
        found = await get_connection_by_id(session, connection_id)
        if found is None:
            raise ConnectionValidationError("Database connection not found or inactive.", 404)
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

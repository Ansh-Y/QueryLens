"""Allowlisted database connection endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.rate_limit import rate_limit_api
from app.api.dependencies.workspace import WorkspaceContext, require_header_workspace_role
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.rbac import Permissions
from app.schemas.connection import ConnectionSummaryResponse
from app.services.connection_service import (
    ConnectionValidationError,
    list_workspace_connections,
    test_workspace_connection_health,
)

router = APIRouter(
    prefix="/connections",
    tags=["connections"],
    dependencies=[Depends(rate_limit_api("api"))],
)


@router.get(
    "",
    response_model=list[ConnectionSummaryResponse],
    summary="List Active Connections",
)
async def get_connections(
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.CONNECTIONS_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> list[ConnectionSummaryResponse]:
    """List active allowlisted database connections scoped to the authorized workspace."""
    return await list_workspace_connections(session, settings, workspace_id=ctx.workspace_id)


@router.post(
    "/{id}/test",
    summary="Test Controlled Demo Connection Readiness",
)
async def test_connection(
    id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.CONNECTIONS_READ)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Test read-only connectivity against an allowlisted connection in the active workspace."""
    try:
        return await test_workspace_connection_health(
            session,
            settings,
            id,
            workspace_id=ctx.workspace_id,
        )
    except ConnectionValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

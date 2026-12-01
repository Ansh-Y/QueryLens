"""Allowlisted database connection endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.schemas.connection import ConnectionSummaryResponse
from app.services.connection_service import list_workspace_connections

router = APIRouter(prefix="/connections", tags=["connections"])


@router.get(
    "",
    response_model=list[ConnectionSummaryResponse],
    summary="List Active Connections",
)
async def get_connections(
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> list[ConnectionSummaryResponse]:
    """List active allowlisted database connections for the active workspace."""
    return await list_workspace_connections(session, settings)

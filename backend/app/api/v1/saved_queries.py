"""Saved Queries workspace-isolated CRUD API endpoints."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.rate_limit import rate_limit_api
from app.api.dependencies.workspace import WorkspaceContext, require_header_workspace_role
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.rbac import Permissions
from app.schemas.saved_query import (
    SavedQueryCreateRequest,
    SavedQueryItemResponse,
    SavedQueryListResponse,
    SavedQueryUpdateRequest,
)
from app.services.saved_query_service import (
    create_workspace_saved_query,
    delete_workspace_saved_query,
    get_workspace_saved_query,
    list_workspace_saved_queries,
    update_workspace_saved_query,
)

router = APIRouter(
    prefix="/saved-queries",
    tags=["saved-queries"],
    dependencies=[Depends(rate_limit_api("api"))],
)


@router.get("", response_model=SavedQueryListResponse, summary="List Saved Queries")
async def list_saved(
    search: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.SAVED_QUERIES_READ)),
    session: AsyncSession = Depends(get_app_db),
) -> SavedQueryListResponse:
    """List workspace-owned saved SQL queries with optional search and pagination."""
    return await list_workspace_saved_queries(
        session,
        workspace_id=ctx.workspace_id,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=SavedQueryItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Saved Query",
)
async def create_saved(
    payload: SavedQueryCreateRequest,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.SAVED_QUERIES_WRITE)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> SavedQueryItemResponse:
    """Validate and save a reusable SQL query within the active workspace."""
    return await create_workspace_saved_query(
        session,
        settings,
        payload,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
    )


@router.get(
    "/{id}",
    response_model=SavedQueryItemResponse,
    summary="Get Saved Query",
)
async def get_saved(
    id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.SAVED_QUERIES_READ)),
    session: AsyncSession = Depends(get_app_db),
) -> SavedQueryItemResponse:
    """Retrieve a single saved query belonging to the active workspace."""
    return await get_workspace_saved_query(session, id, workspace_id=ctx.workspace_id)


@router.patch(
    "/{id}",
    response_model=SavedQueryItemResponse,
    summary="Update Saved Query",
)
async def patch_saved(
    id: uuid.UUID,
    payload: SavedQueryUpdateRequest,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.SAVED_QUERIES_WRITE)),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> SavedQueryItemResponse:
    """Partially update title, description, SQL text, connection, or tags of a saved query."""
    return await update_workspace_saved_query(
        session,
        settings,
        id,
        payload,
        workspace_id=ctx.workspace_id,
    )


@router.delete(
    "/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete Saved Query",
)
async def remove_saved(
    id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_header_workspace_role(Permissions.SAVED_QUERIES_WRITE)),
    session: AsyncSession = Depends(get_app_db),
) -> Response:
    """Delete a saved query belonging to the active workspace."""
    await delete_workspace_saved_query(session, id, workspace_id=ctx.workspace_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

"""Workspace management and RBAC membership endpoints."""

import uuid

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.rate_limit import (
    rate_limit_api,
    require_workspace_role_with_heavy_limit,
)
from app.api.dependencies.workspace import WorkspaceContext, require_path_workspace_role
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.rbac import Permissions
from app.models.user import User
from app.schemas.workspace import (
    DemoSeedResponse,
    WorkspaceCreateRequest,
    WorkspaceItemResponse,
    WorkspaceListResponse,
    WorkspaceMemberInviteRequest,
    WorkspaceMemberListResponse,
    WorkspaceMemberResponse,
    WorkspaceMemberRoleUpdateRequest,
    WorkspaceUpdateRequest,
)
from app.services.demo_seed_service import seed_workspace_demo_data
from app.services.workspace_service import (
    add_workspace_member,
    create_user_workspace,
    delete_workspace,
    get_workspace_members_directory,
    get_workspace_summary,
    list_user_workspaces,
    remove_workspace_member,
    update_workspace,
    update_workspace_member_role,
)

router = APIRouter(
    prefix="/workspaces",
    tags=["workspaces"],
    dependencies=[Depends(rate_limit_api("api"))],
)


@router.get(
    "",
    response_model=WorkspaceListResponse,
    summary="List User Workspaces",
)
async def list_workspaces(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_app_db),
) -> WorkspaceListResponse:
    """List all workspaces the authenticated user is a member of."""
    return await list_user_workspaces(session, current_user)


@router.post(
    "",
    response_model=WorkspaceItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create Workspace",
)
async def create_workspace(
    payload: WorkspaceCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> WorkspaceItemResponse:
    """Create a new workspace owned by the authenticated user."""
    return await create_user_workspace(session, settings, current_user, payload)


@router.get(
    "/{id}",
    response_model=WorkspaceItemResponse,
    summary="Get Workspace Details",
)
async def get_workspace(
    ctx: WorkspaceContext = Depends(require_path_workspace_role(Permissions.WORKSPACE_READ)),
    session: AsyncSession = Depends(get_app_db),
) -> WorkspaceItemResponse:
    """Return workspace metadata and caller role."""
    return await get_workspace_summary(session, ctx.workspace, ctx.role)


@router.patch(
    "/{id}",
    response_model=WorkspaceItemResponse,
    summary="Update Workspace",
)
async def patch_workspace(
    payload: WorkspaceUpdateRequest,
    ctx: WorkspaceContext = Depends(require_path_workspace_role(Permissions.WORKSPACE_UPDATE)),
    session: AsyncSession = Depends(get_app_db),
) -> WorkspaceItemResponse:
    """Update workspace metadata (OWNER or ADMIN)."""
    return await update_workspace(session, ctx.workspace, ctx.role, payload)


@router.delete(
    "/{id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete Workspace",
)
async def remove_workspace(
    ctx: WorkspaceContext = Depends(require_path_workspace_role(Permissions.WORKSPACE_DELETE)),
    session: AsyncSession = Depends(get_app_db),
) -> Response:
    """Delete workspace permanently (OWNER only)."""
    await delete_workspace(session, ctx.workspace)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{id}/members",
    response_model=WorkspaceMemberListResponse,
    summary="List Workspace Members",
)
async def list_members(
    ctx: WorkspaceContext = Depends(require_path_workspace_role(Permissions.MEMBERS_READ)),
    session: AsyncSession = Depends(get_app_db),
) -> WorkspaceMemberListResponse:
    """List workspace members and RBAC roles."""
    return await get_workspace_members_directory(session, ctx.workspace_id)


@router.post(
    "/{id}/members",
    response_model=WorkspaceMemberResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add Workspace Member",
)
async def invite_member(
    payload: WorkspaceMemberInviteRequest,
    ctx: WorkspaceContext = Depends(require_path_workspace_role(Permissions.MEMBERS_MANAGE)),
    session: AsyncSession = Depends(get_app_db),
) -> WorkspaceMemberResponse:
    """Add an existing user to the workspace (OWNER or ADMIN with escalation guards)."""
    return await add_workspace_member(
        session,
        workspace_id=ctx.workspace_id,
        actor_role=ctx.role,
        payload=payload,
    )


@router.patch(
    "/{id}/members/{user_id}",
    response_model=WorkspaceMemberResponse,
    summary="Update Member Role",
)
async def patch_member_role(
    user_id: uuid.UUID,
    payload: WorkspaceMemberRoleUpdateRequest,
    ctx: WorkspaceContext = Depends(require_path_workspace_role(Permissions.MEMBERS_MANAGE)),
    session: AsyncSession = Depends(get_app_db),
) -> WorkspaceMemberResponse:
    """Update an existing workspace member's RBAC role."""
    return await update_workspace_member_role(
        session,
        workspace_id=ctx.workspace_id,
        actor_role=ctx.role,
        target_user_id=user_id,
        payload=payload,
    )


@router.delete(
    "/{id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove Workspace Member",
)
async def delete_member(
    user_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_path_workspace_role(Permissions.MEMBERS_MANAGE)),
    session: AsyncSession = Depends(get_app_db),
) -> Response:
    """Remove a workspace member while preserving at least one OWNER."""
    await remove_workspace_member(
        session,
        workspace_id=ctx.workspace_id,
        actor_role=ctx.role,
        target_user_id=user_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{id}/seed-demo",
    response_model=DemoSeedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Seed Guided Demo Scenarios",
)
async def seed_workspace_demo_scenarios(
    ctx: WorkspaceContext = Depends(
        require_workspace_role_with_heavy_limit(
            Permissions.BENCHMARKS_WRITE,
            bucket="seed_demo",
            from_path=True,
        )
    ),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> DemoSeedResponse:
    """Safely populate or reset real demo EXPLAIN plans, recommendations, and benchmarks."""
    summary = await seed_workspace_demo_data(
        session,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        settings=settings,
    )
    await session.commit()
    return DemoSeedResponse.model_validate(summary)

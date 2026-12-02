"""FastAPI dependencies enforcing workspace membership, RBAC, and DB RLS context."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Path, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.core.database import get_app_db, set_async_workspace_context
from app.core.rbac import WorkspaceRole, has_permission, normalize_workspace_role
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories.workspace_repo import (
    get_default_membership_for_user,
    get_workspace_by_id,
    get_workspace_membership,
)


@dataclass(frozen=True, slots=True)
class WorkspaceContext:
    """Verified workspace authorization context bound to the current request session."""

    user: User
    workspace_id: uuid.UUID
    workspace: Workspace
    member: WorkspaceMember
    role: WorkspaceRole


async def _authorize_workspace(
    session: AsyncSession,
    *,
    current_user: User,
    requested_workspace_id: uuid.UUID | None,
    permission: str,
) -> WorkspaceContext:
    if requested_workspace_id is not None:
        workspace = await get_workspace_by_id(session, requested_workspace_id)
        if workspace is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found.",
            )
        member = await get_workspace_membership(
            session,
            workspace_id=workspace.id,
            user_id=current_user.id,
        )
        if member is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: you are not a member of this workspace.",
            )
    else:
        default_row = await get_default_membership_for_user(session, current_user.id)
        if default_row is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: user does not belong to any workspace.",
            )
        workspace, member = default_row

    if not has_permission(member.role, permission):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Access denied: workspace role '{member.role}' lacks permission '{permission}'."
            ),
        )

    await set_async_workspace_context(session, workspace.id)
    return WorkspaceContext(
        user=current_user,
        workspace_id=workspace.id,
        workspace=workspace,
        member=member,
        role=normalize_workspace_role(member.role),
    )


def require_header_workspace_role(
    permission: str,
) -> Callable[..., Awaitable[WorkspaceContext]]:
    """Require authenticated membership + `permission` resolved from `X-Workspace-Id` or default."""

    async def _dependency(
        x_workspace_id: uuid.UUID | None = Header(default=None, alias="X-Workspace-Id"),
        current_user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_app_db),
    ) -> WorkspaceContext:
        return await _authorize_workspace(
            session,
            current_user=current_user,
            requested_workspace_id=x_workspace_id,
            permission=permission,
        )

    return _dependency


def require_path_workspace_role(
    permission: str,
) -> Callable[..., Awaitable[WorkspaceContext]]:
    """Require authenticated membership + `permission` for `/workspaces/{id}` routes."""

    async def _dependency(
        id: uuid.UUID = Path(...),
        current_user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_app_db),
    ) -> WorkspaceContext:
        return await _authorize_workspace(
            session,
            current_user=current_user,
            requested_workspace_id=id,
            permission=permission,
        )

    return _dependency

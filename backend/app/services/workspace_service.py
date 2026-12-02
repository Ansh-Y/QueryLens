"""Workspace management and RBAC membership business logic."""

import re
import uuid

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import set_async_workspace_context
from app.core.rbac import (
    can_assign_role,
    can_modify_member,
    normalize_workspace_role,
)
from app.core.security import CredentialCipher, CredentialEncryptionError
from app.models.connection import DBConnection
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories.auth_repo import get_user_by_email, get_user_by_id
from app.repositories.workspace_repo import (
    count_workspace_members,
    count_workspace_owners,
    get_workspace_membership,
    list_workspace_members_with_users,
    list_workspaces_for_user,
)
from app.schemas.workspace import (
    WorkspaceCreateRequest,
    WorkspaceItemResponse,
    WorkspaceListResponse,
    WorkspaceMemberInviteRequest,
    WorkspaceMemberListResponse,
    WorkspaceMemberResponse,
    WorkspaceMemberRoleUpdateRequest,
    WorkspaceUpdateRequest,
)


def _generate_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace"
    return f"{base[:96]}-{uuid.uuid4().hex[:8]}"


def _to_workspace_item(ws: Workspace, role: str, member_count: int) -> WorkspaceItemResponse:
    return WorkspaceItemResponse(
        id=ws.id,
        name=ws.name,
        slug=ws.slug,
        owner_id=ws.owner_id,
        role=normalize_workspace_role(role),
        member_count=member_count,
        created_at=ws.created_at,
        updated_at=ws.updated_at,
    )


def _to_member_response(member: WorkspaceMember, user: User) -> WorkspaceMemberResponse:
    return WorkspaceMemberResponse(
        id=member.id,
        workspace_id=member.workspace_id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=normalize_workspace_role(member.role),
        joined_at=member.created_at,
    )


async def list_user_workspaces(
    session: AsyncSession,
    user: User,
) -> WorkspaceListResponse:
    """List workspaces where `user` holds an authorized membership."""
    rows = await list_workspaces_for_user(session, user.id)
    items = [_to_workspace_item(ws, role, count) for ws, role, count in rows]
    return WorkspaceListResponse(items=items, total_count=len(items))


async def create_user_workspace(
    session: AsyncSession,
    settings: Settings,
    user: User,
    payload: WorkspaceCreateRequest,
) -> WorkspaceItemResponse:
    """Create a workspace owned by `user` and seed an isolated demo DB connection."""
    workspace = Workspace(
        name=payload.name,
        slug=_generate_slug(payload.name),
        owner_id=user.id,
    )
    session.add(workspace)
    await session.flush()

    owner_member = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=user.id,
        role="owner",
    )
    session.add(owner_member)
    await session.flush()

    await set_async_workspace_context(session, workspace.id)
    demo_spec = settings.resolved_demo_connection
    if (
        demo_spec.password
        and settings.credential_encryption_key
        and "replace-with" not in settings.credential_encryption_key.lower()
    ):
        try:
            encrypted_pw = CredentialCipher(settings.credential_encryption_key).encrypt(
                demo_spec.password
            )
            demo_conn = DBConnection(
                workspace_id=workspace.id,
                name="Controlled Demo DB (querylens_demo)",
                engine="postgresql",
                host=demo_spec.host,
                port=demo_spec.port,
                database_name=demo_spec.database_name,
                username=demo_spec.username,
                encrypted_password=encrypted_pw,
                ssl_mode=demo_spec.ssl_mode,
                is_demo=True,
                allow_explain_analyze=False,
                is_active=True,
            )
            session.add(demo_conn)
        except CredentialEncryptionError:
            pass

    await session.commit()
    await session.refresh(workspace)
    return _to_workspace_item(workspace, "owner", 1)


async def get_workspace_summary(
    session: AsyncSession,
    workspace: Workspace,
    role: str,
) -> WorkspaceItemResponse:
    """Build single-workspace detail response."""
    total_members = await count_workspace_members(session, workspace.id)
    return _to_workspace_item(workspace, role, total_members)


async def update_workspace(
    session: AsyncSession,
    workspace: Workspace,
    role: str,
    payload: WorkspaceUpdateRequest,
) -> WorkspaceItemResponse:
    """Update workspace display name (requires OWNER or ADMIN role)."""
    workspace.name = payload.name
    await session.commit()
    await session.refresh(workspace)
    total_members = await count_workspace_members(session, workspace.id)
    return _to_workspace_item(workspace, role, total_members)


async def delete_workspace(
    session: AsyncSession,
    workspace: Workspace,
) -> None:
    """Delete a workspace cleanly (OWNER only)."""
    await session.delete(workspace)
    await session.commit()


async def get_workspace_members_directory(
    session: AsyncSession,
    workspace_id: uuid.UUID,
) -> WorkspaceMemberListResponse:
    """List members and roles belonging to `workspace_id`."""
    rows = await list_workspace_members_with_users(session, workspace_id)
    items = [_to_member_response(member, member_user) for member, member_user in rows]
    return WorkspaceMemberListResponse(
        workspace_id=workspace_id,
        items=items,
        total_count=len(items),
    )


async def add_workspace_member(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    actor_role: str,
    payload: WorkspaceMemberInviteRequest,
) -> WorkspaceMemberResponse:
    """Assign an existing user to a workspace while blocking privilege escalation."""
    if not can_assign_role(actor_role, payload.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{actor_role}' is not permitted to assign role '{payload.role}'.",
        )

    target_user = await get_user_by_email(session, payload.email)
    if target_user is None or not target_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active user with that email address was not found.",
        )

    existing = await get_workspace_membership(
        session, workspace_id=workspace_id, user_id=target_user.id
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already a member of this workspace.",
        )

    member = WorkspaceMember(
        workspace_id=workspace_id,
        user_id=target_user.id,
        role=payload.role,
    )
    session.add(member)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already a member of this workspace.",
        ) from exc
    await session.refresh(member)
    return _to_member_response(member, target_user)


async def update_workspace_member_role(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    actor_role: str,
    target_user_id: uuid.UUID,
    payload: WorkspaceMemberRoleUpdateRequest,
) -> WorkspaceMemberResponse:
    """Change a member's RBAC role while protecting OWNER seats and preventing escalation."""
    target_member = await get_workspace_membership(
        session, workspace_id=workspace_id, user_id=target_user_id
    )
    if target_member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace member not found.",
        )

    if not can_modify_member(actor_role, target_member.role, payload.role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{actor_role}' cannot change member from "
                f"'{target_member.role}' to '{payload.role}'."
            ),
        )

    if target_member.role == "owner" and payload.role != "owner":
        owner_count = await count_workspace_owners(session, workspace_id)
        if owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote the last workspace owner.",
            )

    target_user = await get_user_by_id(session, target_user_id)
    if target_user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    target_member.role = payload.role
    await session.commit()
    await session.refresh(target_member)
    return _to_member_response(target_member, target_user)


async def remove_workspace_member(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    actor_role: str,
    target_user_id: uuid.UUID,
) -> None:
    """Remove a workspace member while preventing removal of the last workspace OWNER."""
    target_member = await get_workspace_membership(
        session, workspace_id=workspace_id, user_id=target_user_id
    )
    if target_member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace member not found.",
        )

    if not can_modify_member(actor_role, target_member.role, None):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{actor_role}' cannot remove member with role '{target_member.role}'.",
        )

    if target_member.role == "owner":
        owner_count = await count_workspace_owners(session, workspace_id)
        if owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot remove the last workspace owner.",
            )

    await session.delete(target_member)
    await session.commit()

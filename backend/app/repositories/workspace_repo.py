"""Data-access repository for workspaces and RBAC memberships."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember


async def get_workspace_by_id(session: AsyncSession, workspace_id: uuid.UUID) -> Workspace | None:
    """Fetch a Workspace row by UUID primary key."""
    return (await session.scalars(select(Workspace).where(Workspace.id == workspace_id))).first()


async def get_workspace_membership(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
) -> WorkspaceMember | None:
    """Fetch the membership record binding `user_id` to `workspace_id`."""
    return (
        await session.scalars(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user_id,
            )
        )
    ).first()


async def get_default_membership_for_user(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> tuple[Workspace, WorkspaceMember] | None:
    """Resolve the user's earliest created workspace membership cleanly."""
    row = (
        await session.execute(
            select(Workspace, WorkspaceMember)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(WorkspaceMember.user_id == user_id)
            .order_by(Workspace.created_at.asc(), Workspace.name.asc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    return row[0], row[1]


async def list_workspaces_for_user(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> list[tuple[Workspace, str, int]]:
    """Return all `(workspace, user_role, member_count)` entries for `user_id`."""
    count_subq = (
        select(
            WorkspaceMember.workspace_id.label("ws_id"),
            func.count(WorkspaceMember.id).label("member_count"),
        )
        .group_by(WorkspaceMember.workspace_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(Workspace, WorkspaceMember.role, func.coalesce(count_subq.c.member_count, 1))
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .outerjoin(count_subq, count_subq.c.ws_id == Workspace.id)
            .where(WorkspaceMember.user_id == user_id)
            .order_by(Workspace.created_at.asc(), Workspace.name.asc())
        )
    ).all()
    return [(row[0], str(row[1]), int(row[2])) for row in rows]


async def count_workspace_members(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    """Count total members in a workspace."""
    total = await session.scalar(
        select(func.count(WorkspaceMember.id)).where(WorkspaceMember.workspace_id == workspace_id)
    )
    return int(total or 0)


async def count_workspace_owners(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    """Count members holding the OWNER role in a workspace."""
    total = await session.scalar(
        select(func.count(WorkspaceMember.id)).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.role == "owner",
        )
    )
    return int(total or 0)


async def list_workspace_members_with_users(
    session: AsyncSession,
    workspace_id: uuid.UUID,
) -> list[tuple[WorkspaceMember, User]]:
    """Return members joined with user identity ordered by role priority and name."""
    rows = (
        await session.execute(
            select(WorkspaceMember, User)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id == workspace_id)
            .order_by(WorkspaceMember.created_at.asc(), User.full_name.asc())
        )
    ).all()
    return [(row[0], row[1]) for row in rows]

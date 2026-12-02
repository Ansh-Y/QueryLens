"""Repository functions for users, refresh tokens, and workspace memberships."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import RefreshToken
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    """Look up a user account by normalized lowercase email address."""
    normalized = email.strip().lower()
    return (await session.scalars(select(User).where(User.email == normalized))).first()


async def get_user_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    """Look up a user account by UUID primary key."""
    return (await session.scalars(select(User).where(User.id == user_id))).first()


async def create_user(
    session: AsyncSession,
    *,
    email: str,
    full_name: str,
    hashed_password: str,
) -> User:
    """Persist a new active user record and flush to assign UUID primary key."""
    user = User(
        email=email.strip().lower(),
        full_name=full_name.strip(),
        hashed_password=hashed_password,
        is_active=True,
    )
    session.add(user)
    await session.flush()
    return user


async def create_refresh_token(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    family_id: uuid.UUID,
    token_hash: str,
    expires_at: datetime,
) -> RefreshToken:
    """Persist hashed refresh-token metadata for rotation and reuse detection."""
    record = RefreshToken(
        user_id=user_id,
        family_id=family_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    session.add(record)
    await session.flush()
    return record


async def get_refresh_token_by_hash(
    session: AsyncSession,
    token_hash: str,
    *,
    for_update: bool = False,
) -> RefreshToken | None:
    """Fetch refresh-token metadata by SHA-256 token hash."""
    stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.scalars(stmt)).first()


async def revoke_refresh_token_family(
    session: AsyncSession,
    family_id: uuid.UUID,
    *,
    reason: str,
    revoked_at: datetime | None = None,
) -> None:
    """Revoke every active refresh token in a compromised or logged-out token family."""
    ts = revoked_at or datetime.now(UTC)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=ts, revoked_reason=reason)
    )


async def is_token_family_active(session: AsyncSession, family_id: uuid.UUID) -> bool:
    """Return True if at least one non-revoked, non-expired refresh token remains in family."""
    now = datetime.now(UTC)
    active_id = await session.scalar(
        select(RefreshToken.id)
        .where(
            RefreshToken.family_id == family_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > now,
        )
        .limit(1)
    )
    return active_id is not None


async def list_user_workspace_rows(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> list[tuple[Workspace, WorkspaceMember]]:
    """Return all workspaces where the user holds an explicit membership row."""
    result = await session.execute(
        select(Workspace, WorkspaceMember)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id)
        .order_by(Workspace.created_at.asc(), Workspace.name.asc())
    )
    return [(row[0], row[1]) for row in result.all()]

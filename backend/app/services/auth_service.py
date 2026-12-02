"""Authentication, token rotation, reuse detection, and user profile service layer."""

import logging
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal, cast

from fastapi import HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import set_async_workspace_context
from app.core.security import (
    CredentialCipher,
    CredentialEncryptionError,
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password_constant_time,
)
from app.models.connection import DBConnection
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories.auth_repo import (
    create_refresh_token,
    create_user,
    get_refresh_token_by_hash,
    get_user_by_email,
    get_user_by_id,
    list_user_workspace_rows,
    revoke_refresh_token_family,
)
from app.schemas.auth import (
    AuthTokenResponse,
    UserLoginRequest,
    UserProfileResponse,
    UserRegisterRequest,
    WorkspaceMembershipSummary,
)

logger = logging.getLogger(__name__)
_VALID_ROLES = {"owner", "admin", "member", "viewer"}


def _slugify_workspace_name(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace"
    suffix = uuid.uuid4().hex[:8]
    return f"{base[:96]}-{suffix}"


def set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    """Attach rotating refresh token as an HttpOnly SameSite cookie scoped to /api/v1/auth."""
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path=f"{settings.api_v1_prefix}/auth",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def clear_refresh_cookie(response: Response, settings: Settings) -> None:
    """Expire the HttpOnly refresh token cookie on logout or session revocation."""
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=f"{settings.api_v1_prefix}/auth",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )


def _normalize_role(raw_role: str) -> Literal["owner", "admin", "member", "viewer"]:
    lowered = raw_role.strip().lower()
    if lowered not in _VALID_ROLES:
        return "member"
    return cast(Literal["owner", "admin", "member", "viewer"], lowered)


async def build_user_profile(
    session: AsyncSession,
    user: User,
) -> UserProfileResponse:
    """Construct user profile response including authorized workspace memberships."""
    rows = await list_user_workspace_rows(session, user.id)
    workspaces = [
        WorkspaceMembershipSummary(
            workspace_id=ws.id,
            name=ws.name,
            slug=ws.slug,
            role=_normalize_role(member.role),
        )
        for ws, member in rows
    ]
    default_ws_id = workspaces[0].workspace_id if workspaces else None
    return UserProfileResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        created_at=user.created_at,
        default_workspace_id=default_ws_id,
        workspaces=workspaces,
    )


async def provision_personal_workspace_for_user(
    session: AsyncSession,
    *,
    user: User,
    settings: Settings,
) -> Workspace:
    """Create an isolated personal workspace (OWNER role) + controlled demo connection."""
    first_name = user.full_name.split()[0] if user.full_name.strip() else "Personal"
    ws_name = f"{first_name[:40]}'s Workspace"
    workspace = Workspace(
        name=ws_name,
        slug=_slugify_workspace_name(ws_name),
        owner_id=user.id,
    )
    session.add(workspace)
    await session.flush()

    membership = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=user.id,
        role="owner",
    )
    session.add(membership)
    await session.flush()

    # Bind workspace RLS context before inserting the workspace-owned demo DBConnection.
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
            await session.flush()
        except CredentialEncryptionError:
            logger.warning(
                "Skipped seeding demo connection for new workspace %s due to missing cipher key.",
                workspace.id,
            )

    return workspace


async def _issue_session_tokens(
    session: AsyncSession,
    response: Response,
    *,
    user: User,
    settings: Settings,
    family_id: uuid.UUID,
) -> tuple[AuthTokenResponse, str]:
    """Mint access JWT + rotating refresh token, persist hashed token, and set cookie."""
    raw_refresh = generate_refresh_token()
    token_hash = hash_refresh_token(raw_refresh)
    expires_at = datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days)
    refresh_row = await create_refresh_token(
        session,
        user_id=user.id,
        family_id=family_id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    access_token, expires_in = create_access_token(
        user_id=user.id,
        email=user.email,
        settings=settings,
        session_family_id=family_id,
    )
    set_refresh_cookie(response, raw_refresh, settings)
    profile = await build_user_profile(session, user)
    token_resp = AuthTokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        active_workspace_id=profile.default_workspace_id,
        user=profile,
    )
    return token_resp, str(refresh_row.id)


async def register_user(
    session: AsyncSession,
    response: Response,
    payload: UserRegisterRequest,
    settings: Settings,
) -> AuthTokenResponse:
    """Register a new account with Argon2id password hashing and personal workspace."""
    existing = await get_user_by_email(session, payload.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    hashed = hash_password(payload.password)
    try:
        user = await create_user(
            session,
            email=payload.email,
            full_name=payload.full_name,
            hashed_password=hashed,
        )
        await provision_personal_workspace_for_user(session, user=user, settings=settings)
        family_id = uuid.uuid4()
        auth_resp, _ = await _issue_session_tokens(
            session,
            response,
            user=user,
            settings=settings,
            family_id=family_id,
        )
        await session.commit()
        return auth_resp
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        ) from exc


async def login_user(
    session: AsyncSession,
    response: Response,
    payload: UserLoginRequest,
    settings: Settings,
) -> AuthTokenResponse:
    """Authenticate user credentials securely without leaking account existence."""
    user = await get_user_by_email(session, payload.email)
    valid_pw = verify_password_constant_time(
        payload.password,
        user.hashed_password if user is not None else None,
    )
    if user is None or not valid_pw or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Ensure pre-existing users without a workspace receive one cleanly if needed.
    existing_ws = await session.scalar(
        select(WorkspaceMember.id).where(WorkspaceMember.user_id == user.id).limit(1)
    )
    if existing_ws is None:
        await provision_personal_workspace_for_user(session, user=user, settings=settings)

    family_id = uuid.uuid4()
    auth_resp, _ = await _issue_session_tokens(
        session,
        response,
        user=user,
        settings=settings,
        family_id=family_id,
    )
    await session.commit()
    return auth_resp


async def create_demo_session(
    session: AsyncSession,
    response: Response,
    *,
    settings: Settings,
) -> AuthTokenResponse:
    """Provision a sandboxed ephemeral demo account (`member` role) with seeded scenarios."""
    from app.services.demo_seed_service import seed_workspace_demo_data

    tag = uuid.uuid4().hex[:10]
    email = f"demo-{tag}@demo.querylens.local"
    user = await create_user(
        session,
        email=email,
        full_name="Interactive Demo Visitor",
        hashed_password=hash_password(secrets.token_urlsafe(32)),
    )
    workspace = Workspace(
        name=f"Interactive Demo ({tag[:6]})",
        slug=_slugify_workspace_name(f"demo-{tag}"),
        owner_id=user.id,
    )
    session.add(workspace)
    await session.flush()

    # Assign restricted 'member' role so destructive workspace/connection actions remain blocked.
    session.add(
        WorkspaceMember(
            workspace_id=workspace.id,
            user_id=user.id,
            role="member",
        )
    )
    await session.flush()

    await seed_workspace_demo_data(
        session,
        workspace_id=workspace.id,
        user_id=user.id,
        settings=settings,
    )
    family_id = uuid.uuid4()
    auth_resp, _ = await _issue_session_tokens(
        session,
        response,
        user=user,
        settings=settings,
        family_id=family_id,
    )
    await session.commit()
    return auth_resp


async def refresh_session(
    session: AsyncSession,
    response: Response,
    *,
    raw_refresh_token: str | None,
    settings: Settings,
) -> AuthTokenResponse:
    """Rotate refresh token atomically and revoke entire family on reuse detection."""
    if not raw_refresh_token or not raw_refresh_token.strip():
        clear_refresh_cookie(response, settings)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_hash = hash_refresh_token(raw_refresh_token.strip())
    token_row = await get_refresh_token_by_hash(session, token_hash, for_update=True)
    if token_row is None:
        clear_refresh_cookie(response, settings)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    now = datetime.now(UTC)
    # Reuse detection: previously rotated or revoked token presented again -> revoke whole family.
    if token_row.revoked_at is not None or token_row.replaced_by_token_id is not None:
        await revoke_refresh_token_family(
            session,
            token_row.family_id,
            reason="refresh_token_reuse_detected",
            revoked_at=now,
        )
        await session.commit()
        clear_refresh_cookie(response, settings)
        logger.warning(
            "Security alert: refresh token reuse detected for user=%s family=%s",
            token_row.user_id,
            token_row.family_id,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token reuse detected; session revoked.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if token_row.is_expired:
        await revoke_refresh_token_family(
            session,
            token_row.family_id,
            reason="refresh_token_expired",
            revoked_at=now,
        )
        await session.commit()
        clear_refresh_cookie(response, settings)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await get_user_by_id(session, token_row.user_id)
    if user is None or not user.is_active:
        await revoke_refresh_token_family(
            session,
            token_row.family_id,
            reason="user_inactive_or_missing",
            revoked_at=now,
        )
        await session.commit()
        clear_refresh_cookie(response, settings)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    auth_resp, new_token_id_str = await _issue_session_tokens(
        session,
        response,
        user=user,
        settings=settings,
        family_id=token_row.family_id,
    )
    token_row.revoked_at = now
    token_row.replaced_by_token_id = uuid.UUID(new_token_id_str)
    token_row.revoked_reason = "rotated"
    await session.commit()
    return auth_resp


async def logout_session(
    session: AsyncSession,
    response: Response,
    *,
    raw_refresh_token: str | None,
    settings: Settings,
) -> None:
    """Revoke the refresh-token session family and clear the HttpOnly refresh cookie."""
    if raw_refresh_token and raw_refresh_token.strip():
        token_hash = hash_refresh_token(raw_refresh_token.strip())
        token_row = await get_refresh_token_by_hash(session, token_hash, for_update=True)
        if token_row is not None:
            await revoke_refresh_token_family(
                session,
                token_row.family_id,
                reason="user_logout",
            )
            await session.commit()
    clear_refresh_cookie(response, settings)

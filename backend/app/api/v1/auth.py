"""Authentication and current-user profile endpoints."""

from urllib.parse import urlsplit

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_user
from app.api.dependencies.rate_limit import rate_limit_api, rate_limit_auth
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.models.user import User
from app.schemas.auth import (
    AuthTokenResponse,
    LogoutResponse,
    RefreshTokenRequest,
    UserLoginRequest,
    UserProfileResponse,
    UserRegisterRequest,
)
from app.services.auth_service import (
    build_user_profile,
    create_demo_session,
    login_user,
    logout_session,
    refresh_session,
    register_user,
)

router = APIRouter(tags=["authentication"])


def _extract_refresh_token(
    request: Request,
    payload: RefreshTokenRequest | None,
    settings: Settings,
) -> str | None:
    cookie_val = request.cookies.get(settings.refresh_cookie_name)
    if cookie_val:
        return cookie_val
    if payload is not None and payload.refresh_token:
        return payload.refresh_token
    return None


def _verify_cookie_csrf(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce Origin/Referer CSRF defense on cookie-authenticated auth endpoints."""
    allowed = {o.rstrip("/") for o in settings.cors_origins_list}
    origin = (request.headers.get("Origin") or "").strip().rstrip("/")
    if origin:
        if origin not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin cookie request rejected by CSRF origin check.",
            )
        return

    referer = (request.headers.get("Referer") or "").strip()
    if referer:
        parsed_ref = urlsplit(referer)
        ref_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}".rstrip("/")
        if ref_origin not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin cookie request rejected by CSRF referer check.",
            )
        return

    has_cookie = settings.refresh_cookie_name in request.cookies
    content_type = (request.headers.get("Content-Type") or "").lower()
    if (
        has_cookie
        and settings.cookie_samesite == "none"
        and settings.app_env.strip().lower() == "production"
        and not content_type.startswith("application/json")
        and not request.headers.get("X-Requested-With")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing CSRF origin verification for cross-site cookie session.",
        )


@router.post(
    "/auth/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_auth("auth_register"))],
    summary="Register User Account",
)
async def auth_register(
    payload: UserRegisterRequest,
    response: Response,
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Create a user account with Argon2id password hashing and personal workspace."""
    return await register_user(session, response, payload, settings)


@router.post(
    "/auth/login",
    response_model=AuthTokenResponse,
    dependencies=[Depends(rate_limit_auth("auth_login"))],
    summary="Authenticate User",
)
async def auth_login(
    payload: UserLoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Verify credentials, issue short-lived access JWT, and set rotating refresh cookie."""
    return await login_user(session, response, payload, settings)


@router.post(
    "/auth/demo",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_auth("auth_demo"))],
    summary="Launch Sandboxed Demo Workspace",
)
async def auth_demo(
    response: Response,
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Create an isolated rate-limited demo session pre-populated with real EXPLAIN scenarios."""
    return await create_demo_session(session, response, settings=settings)


@router.post(
    "/auth/refresh",
    response_model=AuthTokenResponse,
    dependencies=[
        Depends(_verify_cookie_csrf),
        Depends(rate_limit_auth("auth_refresh", limit_multiplier=3)),
    ],
    summary="Rotate Refresh Token",
)
async def auth_refresh(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest | None = Body(default=None),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Rotate refresh token, detect token reuse, and issue a fresh access JWT."""
    raw_token = _extract_refresh_token(request, payload, settings)
    return await refresh_session(
        session,
        response,
        raw_refresh_token=raw_token,
        settings=settings,
    )


@router.post(
    "/auth/logout",
    response_model=LogoutResponse,
    dependencies=[Depends(_verify_cookie_csrf), Depends(rate_limit_api("api"))],
    summary="Logout and Revoke Session",
)
async def auth_logout(
    request: Request,
    response: Response,
    payload: RefreshTokenRequest | None = Body(default=None),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> LogoutResponse:
    """Revoke active refresh token family and expire HttpOnly cookie."""
    raw_token = _extract_refresh_token(request, payload, settings)
    await logout_session(
        session,
        response,
        raw_refresh_token=raw_token,
        settings=settings,
    )
    return LogoutResponse()


@router.get(
    "/users/me",
    response_model=UserProfileResponse,
    dependencies=[Depends(rate_limit_api("api"))],
    summary="Get Current Authenticated User",
)
async def users_me(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_app_db),
) -> UserProfileResponse:
    """Return authenticated user profile and authorized workspaces."""
    return await build_user_profile(session, current_user)

"""Authentication dependency validating JWT bearer tokens and session revocation."""

import secrets
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.security import (
    AuthConfigurationError,
    TokenValidationError,
    decode_access_token,
)
from app.models.user import User
from app.repositories.auth_repo import get_user_by_id, is_token_family_active

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Authenticate Bearer JWT, validate issuer/audience/expiry/family, and return active User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials, settings)
    except AuthConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service is misconfigured.",
        ) from exc
    except TokenValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication subject.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    fid_raw = payload.get("fid")
    if fid_raw is not None:
        try:
            family_id = uuid.UUID(str(fid_raw))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token session claim.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        if not await is_token_family_active(session, family_id):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been revoked. Please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    user = await get_user_by_id(session, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found or inactive.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def require_metrics_access(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_app_db),
    settings: Settings = Depends(get_settings),
) -> str:
    """Authorize Prometheus/telemetry access via dedicated scrape token or user JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Metrics authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    configured_token = (settings.metrics_bearer_token or "").strip()
    if configured_token and secrets.compare_digest(credentials.credentials, configured_token):
        return "metrics-scraper"

    user = await get_current_user(credentials=credentials, session=session, settings=settings)
    return str(user.id)

"""FastAPI dependencies and client-identity helpers for endpoint rate limiting."""

import ipaddress
import logging
from collections.abc import Awaitable, Callable

from fastapi import Depends, HTTPException, Request, status

from app.api.dependencies.workspace import (
    WorkspaceContext,
    require_header_workspace_role,
    require_path_workspace_role,
)
from app.core.config import Settings, get_settings
from app.core.security import AuthConfigurationError, TokenValidationError, decode_access_token
from app.services.rate_limit_service import RateLimitDecision, get_rate_limit_service

logger = logging.getLogger(__name__)


def _is_trusted_proxy(ip_str: str, trusted_entries: set[str]) -> bool:
    if not trusted_entries:
        return False
    if ip_str in trusted_entries:
        return True
    try:
        peer_addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    for entry in trusted_entries:
        try:
            if peer_addr in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def extract_client_ip(request: Request, settings: Settings) -> str:
    """Resolve client IP from rightmost untrusted X-Forwarded-For hop behind proxies."""
    peer_ip = request.client.host if request.client and request.client.host else "unknown"
    trusted = settings.trusted_proxy_ips_set
    if _is_trusted_proxy(peer_ip, trusted):
        xff = request.headers.get("X-Forwarded-For", "")
        hops = [hop.strip() for hop in xff.split(",") if hop.strip()]
        # Walk right-to-left so client-injected leading spoof headers are skipped safely
        for hop in reversed(hops):
            if not _is_trusted_proxy(hop, trusted):
                return hop
        if hops:
            return hops[0]
    return peer_ip


def _extract_verified_subject(request: Request, settings: Settings) -> str | None:
    """Resolve authenticated JWT subject strictly after signature & claim validation."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.lower().startswith("bearer "):
        return None
    raw_token = auth_header[7:].strip()
    if not raw_token:
        return None
    try:
        payload = decode_access_token(raw_token, settings)
        sub = payload.get("sub")
        return str(sub) if sub else None
    except (TokenValidationError, AuthConfigurationError):
        return None


def _build_rate_limit_headers(decision: RateLimitDecision) -> dict[str, str]:
    headers = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Reset": str(decision.reset_seconds),
    }
    if not decision.allowed and decision.retry_after_seconds > 0:
        headers["Retry-After"] = str(decision.retry_after_seconds)
    return headers


def _enforce_decision(request: Request, decision: RateLimitDecision) -> None:
    headers = _build_rate_limit_headers(decision)
    request.state.rate_limit_headers = headers

    if decision.backend_unavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Rate limiting service temporarily unavailable.",
            headers=headers,
        )
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait before retrying.",
            headers=headers,
        )


def rate_limit_auth(
    bucket: str,
    *,
    limit_multiplier: int = 1,
) -> Callable[..., Awaitable[None]]:
    """Apply strict IP-based rate limit on authentication endpoints."""

    async def _dependency(
        request: Request,
        settings: Settings = Depends(get_settings),
    ) -> None:
        client_ip = extract_client_ip(request, settings)
        limit = max(1, settings.rate_limit_auth_requests * limit_multiplier)
        fail_closed = settings.rate_limit_auth_fail_closed or not settings.rate_limit_fail_open
        decision = await get_rate_limit_service().check_limit(
            settings,
            bucket=bucket,
            subject_key=f"ip:{client_ip}",
            limit=limit,
            window_seconds=settings.rate_limit_auth_window_seconds,
            fail_closed=fail_closed,
        )
        _enforce_decision(request, decision)

    return _dependency


def rate_limit_api(bucket: str = "api") -> Callable[..., Awaitable[None]]:
    """Apply verified-user (or client-IP fallback) rate limit to standard API routes."""

    async def _dependency(
        request: Request,
        settings: Settings = Depends(get_settings),
    ) -> None:
        verified_user_id = _extract_verified_subject(request, settings)
        subject_key = (
            f"user:{verified_user_id}"
            if verified_user_id is not None
            else f"ip:{extract_client_ip(request, settings)}"
        )
        decision = await get_rate_limit_service().check_limit(
            settings,
            bucket=bucket,
            subject_key=subject_key,
            limit=settings.rate_limit_api_requests,
            window_seconds=settings.rate_limit_api_window_seconds,
            fail_closed=not settings.rate_limit_fail_open,
        )
        _enforce_decision(request, decision)

    return _dependency


def require_workspace_role_with_heavy_limit(
    permission: str,
    *,
    bucket: str,
    from_path: bool = False,
) -> Callable[..., Awaitable[WorkspaceContext]]:
    """Authenticate workspace role AND enforce per-user heavy operation rate limit."""
    base_dep = (
        require_path_workspace_role(permission)
        if from_path
        else require_header_workspace_role(permission)
    )

    async def _dependency(
        request: Request,
        ctx: WorkspaceContext = Depends(base_dep),
        settings: Settings = Depends(get_settings),
    ) -> WorkspaceContext:
        decision = await get_rate_limit_service().check_limit(
            settings,
            bucket=bucket,
            subject_key=f"user:{ctx.user.id}",
            limit=settings.rate_limit_heavy_requests,
            window_seconds=settings.rate_limit_heavy_window_seconds,
            fail_closed=not settings.rate_limit_fail_open,
        )
        _enforce_decision(request, decision)
        return ctx

    return _dependency

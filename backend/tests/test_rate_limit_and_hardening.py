"""Stage 4 tests for Redis Lua rate limiting, security headers, CORS, body size limits, and logs."""

import io
import logging
import uuid
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.logging import JsonLogFormatter
from app.core.security import create_access_token
from app.main import app
from app.middleware.security import RequestSizeLimitMiddleware
from app.services.rate_limit_service import RateLimitService


class _FakeLuaRedis:
    """In-memory deterministic evaluator simulating our sliding-window Redis Lua script."""

    def __init__(self) -> None:
        self.buckets: dict[str, list[int]] = {}

    async def eval(
        self,
        _script: str,
        _numkeys: int,
        key: str,
        now_ms_s: str,
        window_ms_s: str,
        limit_s: str,
        _member: str,
    ) -> list[int]:
        now_ms = int(now_ms_s)
        window_ms = int(window_ms_s)
        limit = int(limit_s)
        entries = [ts for ts in self.buckets.get(key, []) if ts > now_ms - window_ms]
        if len(entries) >= limit:
            oldest = min(entries)
            retry_ms = max(1000, oldest + window_ms - now_ms)
            self.buckets[key] = entries
            return [0, 0, (retry_ms + 999) // 1000]
        entries.append(now_ms)
        self.buckets[key] = entries
        return [1, max(0, limit - len(entries)), (window_ms + 999) // 1000]


def _hardened_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "credential_encryption_key": Fernet.generate_key().decode("utf-8"),
        "demo_db_readonly_password": "demo-ro-password",
        "jwt_secret_key": "Stage4HardeningSecretKeyWithSufficientEntropy32Bytes!!",
        "jwt_issuer": "querylens-api",
        "jwt_audience": "querylens-app",
        "rate_limit_enabled": True,
        "rate_limit_auth_requests": 3,
        "rate_limit_auth_window_seconds": 60,
        "rate_limit_api_requests": 5,
        "rate_limit_api_window_seconds": 60,
        "rate_limit_heavy_requests": 2,
        "rate_limit_heavy_window_seconds": 60,
        "rate_limit_fail_open": True,
        "rate_limit_auth_fail_closed": False,
        "trusted_proxy_ips": "",
        "max_request_body_bytes": 1024,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


async def test_auth_rate_limit_enforces_429_and_blocks_xff_spoofing(
    api_client: AsyncClient,
) -> None:
    fake_redis = _FakeLuaRedis()
    limiter = RateLimitService()

    @asynccontextmanager
    async def fake_client(_settings: Settings):  # type: ignore[no-untyped-def]
        yield fake_redis

    settings = _hardened_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()

    try:
        with (
            patch.object(limiter, "_redis_client", side_effect=fake_client),
            patch(
                "app.api.dependencies.rate_limit.get_rate_limit_service",
                return_value=limiter,
            ),
            patch("app.api.v1.auth.login_user", new=AsyncMock(side_effect=[])) as mock_login,
        ):
            from fastapi import HTTPException

            mock_login.side_effect = HTTPException(status_code=401, detail="Invalid credentials.")
            # 3 attempts succeed (returning 401 from invalid login); even spoofed X-Forwarded-For
            # headers must map to the exact same peer IP bucket because trusted_proxy_ips is empty.
            for idx in range(3):
                r = await api_client.post(
                    "/api/v1/auth/login",
                    headers={"X-Forwarded-For": f"203.0.113.{idx + 10}"},
                    json={"email": "victim@example.com", "password": f"attempt-{idx}"},
                )
                assert r.status_code == 401
                assert r.headers["X-RateLimit-Limit"] == "3"
                assert r.headers["X-RateLimit-Remaining"] == str(2 - idx)

            blocked = await api_client.post(
                "/api/v1/auth/login",
                headers={"X-Forwarded-For": "198.51.100.99"},
                json={"email": "victim@example.com", "password": "attempt-4"},
            )
            assert blocked.status_code == 429
            assert int(blocked.headers["Retry-After"]) >= 1
            assert blocked.headers["X-RateLimit-Remaining"] == "0"
    finally:
        app.dependency_overrides.clear()


async def test_rate_limit_user_isolation_and_fail_open_vs_fail_closed(
    api_client: AsyncClient,
) -> None:
    fake_redis = _FakeLuaRedis()
    limiter = RateLimitService()

    @asynccontextmanager
    async def fake_client(_settings: Settings):  # type: ignore[no-untyped-def]
        yield fake_redis

    @asynccontextmanager
    async def broken_client(_settings: Settings):  # type: ignore[no-untyped-def]
        raise RedisConnectionError("Redis connection lost")
        yield  # pragma: no cover

    settings = _hardened_settings(rate_limit_api_requests=2)
    u1_id = uuid.uuid4()
    u2_id = uuid.uuid4()
    u1_tok, _ = create_access_token(user_id=u1_id, email="u1@example.com", settings=settings)
    u2_tok, _ = create_access_token(user_id=u2_id, email="u2@example.com", settings=settings)

    async def _fake_get_user(_s: object, uid: uuid.UUID) -> object:
        return type("U", (), {"id": uid, "email": f"{uid}@example.com", "is_active": True})()

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()

    try:
        with (
            patch.object(limiter, "_redis_client", side_effect=fake_client),
            patch(
                "app.api.dependencies.rate_limit.get_rate_limit_service",
                return_value=limiter,
            ),
            patch("app.api.dependencies.auth.get_user_by_id", new=_fake_get_user),
            patch(
                "app.services.workspace_service.list_workspaces_for_user",
                new=AsyncMock(return_value=[]),
            ),
        ):
            # User 1 exhausts 2 API requests -> 3rd gets 429
            for _ in range(2):
                ok1 = await api_client.get(
                    "/api/v1/workspaces",
                    headers={"Authorization": f"Bearer {u1_tok}"},
                )
                assert ok1.status_code == 200
            blocked1 = await api_client.get(
                "/api/v1/workspaces",
                headers={"Authorization": f"Bearer {u1_tok}"},
            )
            assert blocked1.status_code == 429

            # User 2 remains unaffected (isolated per verified JWT subject)
            ok2 = await api_client.get(
                "/api/v1/workspaces",
                headers={"Authorization": f"Bearer {u2_tok}"},
            )
            assert ok2.status_code == 200

        # Verify explicit fail-open vs fail-closed policy on Redis outage
        with (
            patch.object(limiter, "_redis_client", side_effect=broken_client),
            patch(
                "app.api.dependencies.rate_limit.get_rate_limit_service",
                return_value=limiter,
            ),
        ):
            d_open = await limiter.check_limit(
                settings,
                bucket="api",
                subject_key="u1",
                limit=5,
                window_seconds=60,
                fail_closed=False,
            )
            assert d_open.allowed is True
            assert d_open.degraded is True

            d_closed = await limiter.check_limit(
                settings,
                bucket="auth_login",
                subject_key="ip:127.0.0.1",
                limit=5,
                window_seconds=60,
                fail_closed=True,
            )
            assert d_closed.allowed is False
            assert d_closed.backend_unavailable is True
    finally:
        app.dependency_overrides.clear()


async def test_security_headers_cors_and_body_size_limit(api_client: AsyncClient) -> None:
    health_resp = await api_client.get("/api/v1/health")
    assert health_resp.status_code == 200
    assert health_resp.headers["X-Content-Type-Options"] == "nosniff"
    assert health_resp.headers["X-Frame-Options"] == "DENY"
    assert health_resp.headers["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in health_resp.headers["Content-Security-Policy"]

    cors_preflight = await api_client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )
    assert cors_preflight.status_code == 200
    assert cors_preflight.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "DELETE" in cors_preflight.headers["access-control-allow-methods"]
    assert "PUT" not in cors_preflight.headers["access-control-allow-methods"]

    cors_get = await api_client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173"},
    )
    assert cors_get.status_code == 200
    assert "X-RateLimit-Remaining" in cors_get.headers["access-control-expose-headers"]

    evil_cors = await api_client.get(
        "/api/v1/health",
        headers={"Origin": "https://evil.example.com"},
    )
    assert "access-control-allow-origin" not in evil_cors.headers

    # Standalone small app verifying exact RequestSizeLimitMiddleware behavior
    tiny_app = FastAPI()
    tiny_app.add_middleware(RequestSizeLimitMiddleware, max_body_bytes=64)

    @tiny_app.post("/echo")
    async def _echo() -> JSONResponse:
        return JSONResponse({"ok": True})

    async with AsyncClient(transport=ASGITransport(app=tiny_app), base_url="http://test") as c:
        ok_small = await c.post("/echo", content=b'{"x":1}')
        assert ok_small.status_code == 200
        too_big = await c.post("/echo", content=b"A" * 200)
        assert too_big.status_code == 413


def test_json_log_formatter_redacts_secrets_and_bearer_tokens() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    record = logging.LogRecord(
        name="security.audit",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=(
            "Failed auth header Authorization=Bearer eyJhbGciOiJIUzI1NiJ9.secret "
            "password=SuperSecret99 postgresql+psycopg://querylens:TopSecretDb@app-postgres/db"
        ),
        args=(),
        exc_info=None,
    )
    formatted = handler.format(record)
    assert "eyJhbGciOiJIUzI1NiJ9.secret" not in formatted
    assert "SuperSecret99" not in formatted
    assert "TopSecretDb" not in formatted
    assert "[REDACTED]" in formatted

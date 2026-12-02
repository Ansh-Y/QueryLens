"""Unit tests for $0/month free-demo execution mode, Upstash/Redis fallback, CSRF & CIDR proxy."""

import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient
from starlette.requests import Request

from app.api.dependencies.rate_limit import extract_client_ip
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.security import AuthConfigurationError, CredentialCipher, validate_production_settings
from app.main import app
from app.schemas.query import QueryAnalyzeRequest
from app.services.cache_service import CacheService
from app.services.health_service import check_readiness
from app.services.query_service import submit_query_analysis
from app.services.rate_limit_service import RateLimitService


def _free_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "app_env": "production",
        "credential_encryption_key": Fernet.generate_key().decode("utf-8"),
        "app_database_url_override": "postgresql://querylens:ownerpw@ep-app.aws.neon.tech/querylens_app?sslmode=require",
        "app_runtime_database_url_override": "postgresql://querylens_runtime:rtp@ep-app.aws.neon.tech/querylens_app?sslmode=require",
        "demo_database_url_override": "postgresql://querylens_readonly:ropw%21123@ep-demo.aws.neon.tech/querylens_demo?sslmode=require",
        "allowed_target_hosts": "ep-demo.aws.neon.tech",
        "jwt_secret_key": "FreeDemoUnitTestSecretKeyWithPlentyOfEntropy48Bytes!!",
        "query_execution_mode": "free_demo",
        "celery_enabled": False,
        "redis_enabled": False,
        "redis_url": "",
        "free_demo_max_concurrent_jobs": 2,
        "free_demo_job_timeout_seconds": 10,
        "cookie_secure": True,
        "cookie_samesite": "none",
        "cors_origins": "https://querylens-web.onrender.com",
        "trusted_proxy_ips": "10.0.0.0/8,172.16.0.0/12",
        "rate_limit_enabled": True,
        "rate_limit_in_memory_fallback": True,
        "rate_limit_auth_requests": 2,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def test_neon_url_normalization_and_demo_spec_parsing() -> None:
    settings = _free_settings()
    assert settings.uses_celery is False
    assert settings.uses_redis is False
    assert settings.app_database_url.startswith("postgresql+psycopg://")
    assert settings.app_runtime_database_url.startswith("postgresql+psycopg://querylens_runtime:")

    spec = settings.resolved_demo_connection
    assert spec.host == "ep-demo.aws.neon.tech"
    assert spec.port == 5432
    assert spec.database_name == "querylens_demo"
    assert spec.username == "querylens_readonly"
    assert spec.password == "ropw!123"
    assert spec.ssl_mode == "require"


async def test_free_demo_submit_runs_inline_without_celery_and_enforces_timeout() -> None:
    settings = _free_settings()
    ws_id = uuid.uuid4()
    conn_id = uuid.uuid4()
    run_id = uuid.uuid4()

    cipher = CredentialCipher(settings.credential_encryption_key)
    fake_conn = SimpleNamespace(
        id=conn_id,
        workspace_id=ws_id,
        host="ep-demo.aws.neon.tech",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password=cipher.encrypt("ropw!123"),
        is_demo=True,
        is_active=True,
    )
    fake_run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        status="pending",
        sql_fingerprint="fp-demo",
        celery_task_id=None,
    )

    session = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    def _complete_inline(q_id: str, w_id: str) -> dict[str, str]:
        assert q_id == str(run_id)
        assert w_id == str(ws_id)
        fake_run.status = "completed"
        return {"status": "completed", "query_run_id": q_id}

    with (
        patch(
            "app.services.query_service.resolve_approved_connection",
            new=AsyncMock(return_value=fake_conn),
        ),
        patch("app.services.query_service.create_query_run", new=AsyncMock(return_value=fake_run)),
        patch(
            "app.services.query_service.execute_query_analysis_sync",
            side_effect=_complete_inline,
        ),
        patch("app.services.query_service.dispatch_analysis_job") as mock_celery_dispatch,
    ):
        resp = await submit_query_analysis(
            session,
            settings,
            QueryAnalyzeRequest(sql="SELECT id FROM orders LIMIT 5", connection_id=conn_id),
            workspace_id=ws_id,
        )

    mock_celery_dispatch.assert_not_called()
    assert resp.status == "completed"
    assert resp.celery_task_id is None
    assert resp.query_run_id == run_id

    # Verify bounded timeout marks QueryRun timed_out cleanly without hanging HTTP worker
    fake_run.status = "running"
    slow_settings = _free_settings(free_demo_job_timeout_seconds=5)

    def _slow_inline(_q: str, _w: str) -> dict[str, str]:
        return {"status": "completed"}

    async def _fake_wait_for(coro, *, timeout=None):  # type: ignore[no-untyped-def]
        if timeout == float(5):
            coro.close()
            raise TimeoutError()
        return await coro

    with (
        patch(
            "app.services.query_service.resolve_approved_connection",
            new=AsyncMock(return_value=fake_conn),
        ),
        patch("app.services.query_service.create_query_run", new=AsyncMock(return_value=fake_run)),
        patch(
            "app.services.query_service.execute_query_analysis_sync",
            side_effect=_slow_inline,
        ),
        patch("app.services.query_service.asyncio.wait_for", side_effect=_fake_wait_for),
        patch("app.services.query_service._mark_run_failed") as mock_mark_failed,
    ):
        await submit_query_analysis(
            session,
            slow_settings,
            QueryAnalyzeRequest(sql="SELECT id FROM orders LIMIT 5", connection_id=conn_id),
            workspace_id=ws_id,
        )
    mock_mark_failed.assert_called_once()
    assert mock_mark_failed.call_args[0][1] == "timed_out"


async def test_redis_disabled_mode_uses_l1_cache_in_memory_limiter_and_clean_health(
    api_client: AsyncClient,
) -> None:
    settings = _free_settings()
    cache = CacheService(l1_capacity=16)
    ws_id = uuid.uuid4()

    # Cache operates on L1 cleanly with 0 redis_errors
    await cache.set_json(
        settings,
        workspace_id=ws_id,
        namespace="plan",
        item_key="run-1",
        payload={"workspace_id": str(ws_id), "node_count": 3},
        ttl_seconds=60,
    )
    hit = await cache.get_json(settings, workspace_id=ws_id, namespace="plan", item_key="run-1")
    assert hit is not None and hit["node_count"] == 3
    assert cache.get_metrics()["redis_errors"] == 0

    # In-memory rate-limit fallback enforces cap cleanly when Redis disabled
    limiter = RateLimitService()
    d1 = await limiter.check_limit(
        settings, bucket="auth_login", subject_key="ip:1.2.3.4", limit=2, window_seconds=60
    )
    d2 = await limiter.check_limit(
        settings, bucket="auth_login", subject_key="ip:1.2.3.4", limit=2, window_seconds=60
    )
    d3 = await limiter.check_limit(
        settings, bucket="auth_login", subject_key="ip:1.2.3.4", limit=2, window_seconds=60
    )
    assert d1.allowed is True and d2.allowed is True
    assert d3.allowed is False and d3.retry_after_seconds >= 1

    # Readiness & Worker endpoints stay healthy in free_demo + redis_enabled=False
    fake_conn = AsyncMock()
    fake_conn.execute = AsyncMock()

    @asynccontextmanager
    async def _ok_connect():
        yield fake_conn

    fake_engine = MagicMock()
    fake_engine.connect = _ok_connect

    with (
        patch("app.services.health_service.async_app_engine", fake_engine),
        patch("app.services.health_service.async_demo_engine", fake_engine),
    ):
        readiness = await check_readiness(settings)
    assert readiness.status == "ready"
    assert readiness.checks.redis.status == "disabled"

    app.dependency_overrides[get_settings] = lambda: settings
    try:
        worker_resp = await api_client.get("/api/v1/health/worker")
        assert worker_resp.status_code == 200
        assert worker_resp.json()["status"] == "disabled"
        assert worker_resp.json()["mode"] == "free_demo"
    finally:
        app.dependency_overrides.clear()


def test_cidr_trusted_proxy_extraction_prevents_spoofing() -> None:
    settings = _free_settings(trusted_proxy_ips="10.0.0.0/8,172.16.0.0/12")
    req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/health",
            "client": ("10.220.14.5", 443),
            "headers": [
                (b"x-forwarded-for", b"198.51.100.99, 203.0.113.42, 172.18.0.2"),
            ],
        }
    )
    # Walks right-to-left skipping trusted 172.18.0.2 -> picks client 203.0.113.42
    assert extract_client_ip(req, settings) == "203.0.113.42"


async def test_cross_origin_refresh_csrf_and_production_invariants(
    api_client: AsyncClient,
) -> None:
    settings = _free_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    try:
        # 1. Cross-origin /auth/refresh from untrusted Origin must be blocked (403)
        evil_resp = await api_client.post(
            "/api/v1/auth/refresh",
            headers={
                "Origin": "https://evil-attacker.example.com",
                "Cookie": "ql_refresh_token=some-cookie",
            },
        )
        assert evil_resp.status_code == 403

        # 2. Form CSRF without Origin/Referer/JSON when SameSite=None cookie sent -> 403
        form_resp = await api_client.post(
            "/api/v1/auth/refresh",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": "ql_refresh_token=some-cookie",
            },
            content=b"foo=bar",
        )
        assert form_resp.status_code == 403
    finally:
        app.dependency_overrides.clear()

    # Production env invariants reject empty ALLOWED_TARGET_HOSTS and unsafe SameSite
    with pytest.raises(AuthConfigurationError):
        validate_production_settings(_free_settings(allowed_target_hosts=""))
    with pytest.raises(AuthConfigurationError):
        validate_production_settings(_free_settings(cookie_secure=False, cookie_samesite="none"))

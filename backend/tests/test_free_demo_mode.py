"""Unit tests for $0/month free-demo execution mode, Upstash/Redis fallback, CSRF & CIDR proxy."""

import asyncio
import threading
import time
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from starlette.requests import Request

from app.api.dependencies.rate_limit import extract_client_ip
from app.core.config import Settings, get_settings
from app.core.database import _psycopg_connect_args, get_app_db
from app.core.security import AuthConfigurationError, CredentialCipher, validate_production_settings
from app.main import app
from app.schemas.query import QueryAnalyzeRequest
from app.services.cache_service import CacheService
from app.services.health_service import check_readiness
from app.services.query_service import _get_free_demo_runtime, submit_query_analysis
from app.services.rate_limit_service import RateLimitService
from app.workers.tasks import FreeDemoCancellationToken, _run_analyze_query_task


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

    # Verify real asyncio.wait_for timeout cancels token, marks timed_out,
    # holds semaphore slot until thread exits, and prevents late completion overwrite.
    fake_run.status = "running"
    slow_settings = _free_settings(free_demo_max_concurrent_jobs=1)
    slow_settings.free_demo_job_timeout_seconds = 0.1  # type: ignore[assignment]
    started_event = threading.Event()
    release_event = threading.Event()
    captured_tokens: list[FreeDemoCancellationToken] = []

    def _slow_cancellable_inline(
        _q: str,
        _w: str,
        *,
        cancel_token: FreeDemoCancellationToken | None = None,
    ) -> dict[str, str]:
        if cancel_token is not None:
            captured_tokens.append(cancel_token)
        started_event.set()
        release_event.wait(timeout=2.0)
        return {"status": "timed_out"}

    with (
        patch(
            "app.services.query_service.resolve_approved_connection",
            new=AsyncMock(return_value=fake_conn),
        ),
        patch("app.services.query_service.create_query_run", new=AsyncMock(return_value=fake_run)),
        patch(
            "app.services.query_service.execute_query_analysis_sync",
            side_effect=_slow_cancellable_inline,
        ),
        patch("app.services.query_service._mark_run_failed") as mock_mark_failed,
    ):
        await submit_query_analysis(
            session,
            slow_settings,
            QueryAnalyzeRequest(sql="SELECT id FROM orders LIMIT 5", connection_id=conn_id),
            workspace_id=ws_id,
        )
        assert started_event.is_set()
        assert len(captured_tokens) == 1
        assert captured_tokens[0].is_cancelled is True
        mock_mark_failed.assert_called_once()
        assert mock_mark_failed.call_args[0][1] == "timed_out"

        # Semaphore remains occupied until slow worker thread finishes cleanly
        runtime = _get_free_demo_runtime(1)
        assert runtime.semaphore.locked() is True
        release_event.set()
        await asyncio.sleep(0.05)
        assert runtime.semaphore.locked() is False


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


async def test_slow_free_demo_sql_does_not_block_concurrent_health_requests(
    api_client: AsyncClient,
) -> None:
    settings = _free_settings(free_demo_max_concurrent_jobs=1, free_demo_job_timeout_seconds=5)
    ws_id = uuid.uuid4()
    conn_id = uuid.uuid4()
    run_id = uuid.uuid4()
    fake_conn = SimpleNamespace(
        id=conn_id,
        workspace_id=ws_id,
        host="ep-demo.aws.neon.tech",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password="enc",
        is_demo=True,
        is_active=True,
    )
    fake_run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        status="running",
        sql_fingerprint="fp-slow",
        celery_task_id=None,
    )
    session = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    worker_entered = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _blocking_db_work(_q: str, _w: str) -> dict[str, str]:
        loop.call_soon_threadsafe(worker_entered.set)
        time.sleep(0.35)
        fake_run.status = "completed"
        return {"status": "completed"}

    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with (
            patch(
                "app.services.query_service.resolve_approved_connection",
                new=AsyncMock(return_value=fake_conn),
            ),
            patch(
                "app.services.query_service.create_query_run",
                new=AsyncMock(return_value=fake_run),
            ),
            patch(
                "app.services.query_service.execute_query_analysis_sync",
                side_effect=_blocking_db_work,
            ),
        ):
            slow_task = asyncio.create_task(
                submit_query_analysis(
                    session,
                    settings,
                    QueryAnalyzeRequest(sql="SELECT id FROM orders LIMIT 5", connection_id=conn_id),
                    workspace_id=ws_id,
                )
            )
            await asyncio.wait_for(worker_entered.wait(), timeout=2.0)

            t0 = time.perf_counter()
            for _ in range(5):
                health_resp = await api_client.get("/api/v1/health")
                assert health_resp.status_code == 200
            elapsed_health = time.perf_counter() - t0
            assert elapsed_health < 0.25, f"Health endpoint blocked by sync job ({elapsed_health}s)"

            result = await slow_task
            assert result.status == "completed"
    finally:
        app.dependency_overrides.clear()


async def test_cancellation_token_cancels_psycopg_and_guards_late_completion() -> None:
    token = FreeDemoCancellationToken()
    fake_psycopg_conn = MagicMock()
    token.set_active_connection(fake_psycopg_conn)
    token.cancel()
    fake_psycopg_conn.cancel.assert_called_once()

    # Late worker arrival after cancellation must abort immediately before writing completed
    late_res = _run_analyze_query_task(
        str(uuid.uuid4()),
        str(uuid.uuid4()),
        cancel_token=token,
    )
    assert late_res["status"] == "timed_out"

    # asyncio.CancelledError during inline execution triggers cancel() and marks failed
    settings = _free_settings(free_demo_max_concurrent_jobs=1, free_demo_job_timeout_seconds=10)
    ws_id = uuid.uuid4()
    conn_id = uuid.uuid4()
    run_id = uuid.uuid4()
    fake_conn = SimpleNamespace(
        id=conn_id,
        workspace_id=ws_id,
        host="ep-demo.aws.neon.tech",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password="enc",
        is_demo=True,
        is_active=True,
    )
    fake_run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        status="queued",
        sql_fingerprint="fp-cancel",
        celery_task_id=None,
    )
    session = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    entered = threading.Event()
    release = threading.Event()
    tokens: list[FreeDemoCancellationToken] = []

    def _cancellable_block(
        _q: str,
        _w: str,
        *,
        cancel_token: FreeDemoCancellationToken | None = None,
    ) -> dict[str, str]:
        if cancel_token is not None:
            tokens.append(cancel_token)
        entered.set()
        release.wait(timeout=2.0)
        return {"status": "failed"}

    with (
        patch(
            "app.services.query_service.resolve_approved_connection",
            new=AsyncMock(return_value=fake_conn),
        ),
        patch("app.services.query_service.create_query_run", new=AsyncMock(return_value=fake_run)),
        patch(
            "app.services.query_service.execute_query_analysis_sync",
            side_effect=_cancellable_block,
        ),
        patch("app.services.query_service._mark_run_failed") as mock_mark_failed,
    ):
        task = asyncio.create_task(
            submit_query_analysis(
                session,
                settings,
                QueryAnalyzeRequest(sql="SELECT id FROM orders LIMIT 5", connection_id=conn_id),
                workspace_id=ws_id,
            )
        )
        while not entered.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert tokens[0].is_cancelled is True
        mock_mark_failed.assert_called_once()
        assert mock_mark_failed.call_args[0][1] == "failed"
        release.set()
        await asyncio.sleep(0.05)


async def test_in_memory_rate_limiter_lru_eviction_concurrency_and_redis_fallback() -> None:
    limiter = RateLimitService()
    settings = _free_settings()

    # Exhaust attacker bucket -> blocked
    assert (
        await limiter.check_limit(
            settings, bucket="auth_login", subject_key="ip:attacker", limit=2, window_seconds=60
        )
    ).allowed is True
    assert (
        await limiter.check_limit(
            settings, bucket="auth_login", subject_key="ip:attacker", limit=2, window_seconds=60
        )
    ).allowed is True
    assert (
        await limiter.check_limit(
            settings, bucket="auth_login", subject_key="ip:attacker", limit=2, window_seconds=60
        )
    ).allowed is False

    # Flood >5000 unrelated keys: LRU eviction MUST NOT flush active blocked attacker window
    for idx in range(5050):
        await limiter.check_limit(
            settings, bucket="api", subject_key=f"ip:flood-{idx}", limit=5, window_seconds=60
        )
    assert len(limiter._mem_windows) <= limiter._MAX_IN_MEMORY_KEYS
    still_blocked = await limiter.check_limit(
        settings, bucket="auth_login", subject_key="ip:attacker", limit=2, window_seconds=60
    )
    assert still_blocked.allowed is False

    # Concurrent calls cannot race past sliding-window limit
    decisions = await asyncio.gather(
        *[
            limiter.check_limit(
                settings,
                bucket="heavy",
                subject_key="user:concurrent-u1",
                limit=5,
                window_seconds=60,
            )
            for _ in range(20)
        ]
    )
    assert sum(1 for d in decisions if d.allowed) == 5
    assert sum(1 for d in decisions if not d.allowed) == 15

    # When Upstash/Redis raises RedisError, rate_limit_in_memory_fallback preserves enforcement
    redis_settings = _free_settings(
        redis_enabled=True, redis_url="rediss://default:pw@ex.upstash.io:6379"
    )

    @asynccontextmanager
    async def _broken_redis(_settings: Settings):  # type: ignore[no-untyped-def]
        raise RedisConnectionError("upstash command quota reached")
        yield  # pragma: no cover

    with patch.object(limiter, "_redis_client", side_effect=_broken_redis):
        f1 = await limiter.check_limit(
            redis_settings, bucket="auth_demo", subject_key="ip:9.9.9.9", limit=1, window_seconds=60
        )
        f2 = await limiter.check_limit(
            redis_settings, bucket="auth_demo", subject_key="ip:9.9.9.9", limit=1, window_seconds=60
        )
    assert f1.allowed is True and f1.degraded is True
    assert f2.allowed is False and f2.degraded is True


def test_neon_connect_args_and_render_free_blueprint_safety() -> None:
    from pathlib import Path

    import yaml

    assert _psycopg_connect_args("require") == {"connect_timeout": 10, "sslmode": "require"}
    assert _psycopg_connect_args(None) == {"connect_timeout": 10}

    bp_path = Path(__file__).resolve().parents[2] / "infrastructure" / "deploy" / "render.free.yaml"
    data = yaml.safe_load(bp_path.read_text(encoding="utf-8"))
    assert "databases" not in data
    services = data["services"]
    assert len(services) == 2

    api_svc = next(s for s in services if s["name"] == "querylens-api")
    web_svc = next(s for s in services if s["name"] == "querylens-web")
    assert api_svc["plan"] == "free"
    assert "preDeployCommand" not in api_svc
    assert "disk" not in api_svc and "disks" not in api_svc
    assert web_svc["runtime"] == "static"
    assert all(s.get("type") != "worker" for s in services)

    env_map = {item["key"]: item.get("value") for item in api_svc["envVars"]}
    assert env_map["QUERY_EXECUTION_MODE"] == "free_demo"
    assert env_map["CELERY_ENABLED"] == "false"
    assert env_map["REDIS_ENABLED"] == "false"
    assert env_map["RUN_MIGRATIONS"] == "true"
    assert env_map["COOKIE_SECURE"] == "true"
    assert env_map["COOKIE_SAMESITE"] == "lax"
    assert env_map["TRUSTED_PROXY_IPS"] == "10.0.0.0/8,172.16.0.0/12"
    routes = web_svc["routes"]
    assert routes[0]["source"] == "/api/*"
    assert routes[1]["source"] == "/*"

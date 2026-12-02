"""Stage 6 tests for observability, Prometheus /metrics, worker health, and prod validation."""

import io
import json
import logging
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.logging import JsonLogFormatter, request_id_ctx_var
from app.core.security import (
    AuthConfigurationError,
    create_access_token,
    validate_production_settings,
)
from app.main import app
from app.services.metrics_service import get_metrics_registry


def _obs_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "credential_encryption_key": Fernet.generate_key().decode("utf-8"),
        "demo_db_readonly_password": "Demo!ReadOnlyPassword99",
        "app_runtime_db_password": "Runtime!Password99",
        "jwt_secret_key": "Stage6ObservabilitySecretKeyWithAtLeast32Bytes!",
        "jwt_issuer": "querylens-api",
        "jwt_audience": "querylens-app",
        "metrics_bearer_token": "Prometheus!ScrapeSecretToken2026",
        "rate_limit_enabled": False,
        "redis_url": "redis://127.0.0.1:6399/0",
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


async def test_metrics_endpoints_require_auth_and_export_safe_telemetry(
    api_client: AsyncClient,
) -> None:
    registry = get_metrics_registry()
    registry.reset()
    settings = _obs_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()

    try:
        # 1. Unauthenticated access MUST be rejected (401)
        assert (await api_client.get("/metrics")).status_code == 401
        assert (await api_client.get("/api/v1/health/metrics")).status_code == 401

        # 2. Wrong bearer token rejected (401)
        bad_resp = await api_client.get(
            "/metrics", headers={"Authorization": "Bearer wrong-scrape-token"}
        )
        assert bad_resp.status_code == 401

        # 3. Record synthetic non-sensitive traffic & worker outcome
        registry.record_http_request(
            method="POST", route="/api/v1/queries/analyze", status_code=202, duration_ms=14.2
        )
        registry.record_worker_task_sync(
            "redis://127.0.0.1:6399/0", status="completed", duration_ms=21.5
        )

        # 4. Scrape /metrics with configured METRICS_BEARER_TOKEN
        prom_resp = await api_client.get(
            "/metrics",
            headers={"Authorization": "Bearer Prometheus!ScrapeSecretToken2026"},
        )
        assert prom_resp.status_code == 200
        assert "querylens_http_requests_total" in prom_resp.text
        assert "querylens_http_request_duration_ms_bucket" in prom_resp.text
        assert "querylens_db_pool_connections" in prom_resp.text
        assert "querylens_cache_events_total" in prom_resp.text
        assert 'querylens_celery_jobs_total{status="completed"} 1' in prom_resp.text
        # Never expose secrets
        assert settings.jwt_secret_key not in prom_resp.text
        assert settings.metrics_bearer_token not in prom_resp.text

        # 5. Authenticated user JWT can read JSON metrics snapshot
        user_id = uuid.uuid4()
        user_obj = SimpleNamespace(
            id=user_id,
            email="obs@example.com",
            full_name="Observer",
            is_active=True,
            created_at=datetime.now(UTC),
        )
        tok, _ = create_access_token(
            user_id=user_id,
            email=user_obj.email,
            settings=settings,
            session_family_id=uuid.uuid4(),
        )
        with (
            patch("app.api.dependencies.auth.get_user_by_id", new=AsyncMock(return_value=user_obj)),
            patch(
                "app.api.dependencies.auth.is_token_family_active",
                new=AsyncMock(return_value=True),
            ),
        ):
            json_resp = await api_client.get(
                "/api/v1/health/metrics",
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert json_resp.status_code == 200
            data = json_resp.json()
            assert data["http"]["total_requests"] >= 3
            assert data["http"]["errors_4xx"] >= 2
            assert "app_db" in data["database_pools"]
            assert data["celery_worker"]["completed"] == 1
    finally:
        app.dependency_overrides.clear()


async def test_worker_health_reports_up_and_degraded_states(api_client: AsyncClient) -> None:
    settings = _obs_settings()
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with patch(
            "app.api.v1.health.celery_app.control.ping",
            return_value=[{"celery@worker-1": {"ok": "pong"}}],
        ):
            up_resp = await api_client.get("/api/v1/health/worker")
            assert up_resp.status_code == 200
            assert up_resp.json()["status"] == "up"
            assert up_resp.json()["workers"] == ["celery@worker-1"]

        with patch("app.api.v1.health.celery_app.control.ping", return_value=[]):
            down_resp = await api_client.get("/api/v1/health/worker")
            assert down_resp.status_code == 503
            assert down_resp.json()["status"] == "down"
    finally:
        app.dependency_overrides.clear()


def test_structured_json_logger_includes_http_fields_and_request_id() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    test_logger = logging.getLogger("querylens.test.obs")
    test_logger.handlers = [handler]
    test_logger.setLevel(logging.INFO)
    test_logger.propagate = False

    token = request_id_ctx_var.set("req-12345")
    try:
        test_logger.info(
            "http_request",
            extra={
                "http_method": "GET",
                "route": "/api/v1/health",
                "status_code": 200,
                "duration_ms": 3.5,
            },
        )
    finally:
        request_id_ctx_var.reset(token)

    payload = json.loads(stream.getvalue().strip())
    assert payload["request_id"] == "req-12345"
    assert payload["http_method"] == "GET"
    assert payload["route"] == "/api/v1/health"
    assert payload["status_code"] == 200
    assert payload["duration_ms"] == 3.5


def test_validate_production_settings_blocks_unsafe_flags() -> None:
    bad_prod = _obs_settings(
        app_env="production",
        cookie_secure=False,
        cors_origins="https://app.querylens.dev",
    )
    with pytest.raises(AuthConfigurationError):
        validate_production_settings(bad_prod)

    good_prod = _obs_settings(
        app_env="production",
        cookie_secure=True,
        cors_origins="https://app.querylens.dev",
    )
    validate_production_settings(good_prod)

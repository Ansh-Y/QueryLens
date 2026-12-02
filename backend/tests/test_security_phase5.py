"""Stage 7 comprehensive security test suite covering JWT, SQLi, RBAC, secrets, and abuse."""

import base64
import json
import uuid
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
from cryptography.fernet import Fernet
from httpx import AsyncClient

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.security import create_access_token
from app.main import app
from app.workers.tasks import analyze_query_task


def _sec_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "credential_encryption_key": Fernet.generate_key().decode("utf-8"),
        "demo_db_readonly_password": "Demo!UltraSecretPassword99",
        "jwt_secret_key": ("Stage7SecuritySuiteStrongSecretKey64BytesMinimumForSHA512Tests!!"),
        "jwt_algorithm": "HS256",
        "jwt_issuer": "querylens-api",
        "jwt_audience": "querylens-app",
        "allowed_target_hosts": "demo-postgres,localhost,127.0.0.1",
        "rate_limit_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _make_unsigned_alg_none_jwt(sub: str, iss: str, aud: str) -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').rstrip(b"=").decode("ascii")
    payload_dict = {
        "sub": sub,
        "type": "access",
        "iss": iss,
        "aud": aud,
        "iat": int(datetime.now(UTC).timestamp()),
        "exp": int((datetime.now(UTC) + timedelta(minutes=15)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    body = (
        base64.urlsafe_b64encode(json.dumps(payload_dict).encode("utf-8"))
        .rstrip(b"=")
        .decode("ascii")
    )
    return f"{hdr}.{body}."


async def test_jwt_attack_vectors_rejected_with_401(api_client: AsyncClient) -> None:
    settings = _sec_settings()
    user_id = uuid.uuid4()
    user_obj = SimpleNamespace(
        id=user_id,
        email="victim@example.com",
        full_name="Victim",
        hashed_password="$argon2id$v=19$m=65536,t=3,p=4$salt$hashvalue",
        is_active=True,
        created_at=datetime.now(UTC),
    )

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    try:
        with (
            patch("app.api.dependencies.auth.get_user_by_id", new=AsyncMock(return_value=user_obj)),
            patch(
                "app.api.dependencies.auth.is_token_family_active",
                new=AsyncMock(return_value=True),
            ),
        ):
            # 1. alg=none unsigned token
            alg_none = _make_unsigned_alg_none_jwt(
                str(user_id), settings.jwt_issuer, settings.jwt_audience
            )
            assert (
                await api_client.get(
                    "/api/v1/users/me", headers={"Authorization": f"Bearer {alg_none}"}
                )
            ).status_code == 401

            # 2. Wrong HS512 algorithm even if signed with same secret
            hs512_tok = jwt.encode(
                {
                    "sub": str(user_id),
                    "type": "access",
                    "iss": settings.jwt_issuer,
                    "aud": settings.jwt_audience,
                    "iat": int(datetime.now(UTC).timestamp()),
                    "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
                    "jti": str(uuid.uuid4()),
                },
                settings.jwt_secret_key,
                algorithm="HS512",
            )
            assert (
                await api_client.get(
                    "/api/v1/users/me", headers={"Authorization": f"Bearer {hs512_tok}"}
                )
            ).status_code == 401

            # 3. Wrong issuer claim
            wrong_iss = jwt.encode(
                {
                    "sub": str(user_id),
                    "type": "access",
                    "iss": "evil-issuer",
                    "aud": settings.jwt_audience,
                    "iat": int(datetime.now(UTC).timestamp()),
                    "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
                    "jti": str(uuid.uuid4()),
                },
                settings.jwt_secret_key,
                algorithm="HS256",
            )
            assert (
                await api_client.get(
                    "/api/v1/users/me", headers={"Authorization": f"Bearer {wrong_iss}"}
                )
            ).status_code == 401

            # 4. Wrong audience claim
            wrong_aud = jwt.encode(
                {
                    "sub": str(user_id),
                    "type": "access",
                    "iss": settings.jwt_issuer,
                    "aud": "wrong-app",
                    "iat": int(datetime.now(UTC).timestamp()),
                    "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
                    "jti": str(uuid.uuid4()),
                },
                settings.jwt_secret_key,
                algorithm="HS256",
            )
            assert (
                await api_client.get(
                    "/api/v1/users/me", headers={"Authorization": f"Bearer {wrong_aud}"}
                )
            ).status_code == 401

            # 5. Refresh/wrong token type stuffed into Bearer header
            wrong_type = jwt.encode(
                {
                    "sub": str(user_id),
                    "type": "refresh",
                    "iss": settings.jwt_issuer,
                    "aud": settings.jwt_audience,
                    "iat": int(datetime.now(UTC).timestamp()),
                    "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
                    "jti": str(uuid.uuid4()),
                },
                settings.jwt_secret_key,
                algorithm="HS256",
            )
            assert (
                await api_client.get(
                    "/api/v1/users/me", headers={"Authorization": f"Bearer {wrong_type}"}
                )
            ).status_code == 401

            # 6. Malformed schemes
            for bad_hdr in ("Bearer", "Token abc", "Bearer not.a.jwt", ""):
                hdrs = {"Authorization": bad_hdr} if bad_hdr else {}
                assert (await api_client.get("/api/v1/users/me", headers=hdrs)).status_code == 401
    finally:
        app.dependency_overrides.clear()


async def test_sql_injection_and_secret_leakage_defenses(api_client: AsyncClient) -> None:
    settings = _sec_settings()
    user_id = uuid.uuid4()
    ws_id = uuid.uuid4()
    now = datetime.now(UTC)

    user_obj = SimpleNamespace(
        id=user_id,
        email="sec-tester@example.com",
        full_name="Security Tester",
        hashed_password="$argon2id$v=19$m=65536,t=3,p=4$fakesalt$NEVERLEAKHASH",
        is_active=True,
        created_at=now,
    )
    ws_obj = SimpleNamespace(
        id=ws_id, name="Sec WS", slug="sec-ws", owner_id=user_id, created_at=now, updated_at=now
    )
    member_obj = SimpleNamespace(
        id=uuid.uuid4(), workspace_id=ws_id, user_id=user_id, role="owner", created_at=now
    )
    tok, _ = create_access_token(
        user_id=user_id,
        email=user_obj.email,
        settings=settings,
        session_family_id=uuid.uuid4(),
    )
    headers = {"Authorization": f"Bearer {tok}", "X-Workspace-Id": str(ws_id)}

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    try:
        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "app.api.dependencies.auth.get_user_by_id",
                    new=AsyncMock(return_value=user_obj),
                )
            )
            stack.enter_context(
                patch(
                    "app.api.dependencies.auth.is_token_family_active",
                    new=AsyncMock(return_value=True),
                )
            )
            stack.enter_context(
                patch(
                    "app.api.dependencies.workspace.get_workspace_by_id",
                    new=AsyncMock(return_value=ws_obj),
                )
            )
            stack.enter_context(
                patch(
                    "app.api.dependencies.workspace.get_workspace_membership",
                    new=AsyncMock(return_value=member_obj),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.auth_service.list_user_workspace_rows",
                    new=AsyncMock(return_value=[(ws_obj, member_obj)]),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.saved_query_service.list_saved_queries",
                    new=AsyncMock(return_value=([], 0)),
                )
            )

            # 1. Stacked statements / DDL / destructive CTE SQL injection attempts MUST be rejected
            for sqli_payload in (
                "SELECT 1; DROP TABLE users; --",
                "SELECT * FROM orders WHERE status = 'paid' OR 1=1; DELETE FROM orders;",
                "WITH x AS (UPDATE orders SET status = 'refunded' RETURNING *) SELECT * FROM x",
                "SELECT pg_terminate_backend(pg_backend_pid())",
                "COPY orders TO PROGRAM 'id'",
            ):
                resp = await api_client.post(
                    "/api/v1/queries/analyze", headers=headers, json={"sql": sqli_payload}
                )
                assert resp.status_code == 422, f"SQLi payload not blocked: {sqli_payload}"

            # 2. Parameterized LIKE search handles SQL metacharacters/quotes without breaking
            sq_search = await api_client.get(
                "/api/v1/saved-queries?search=%27%3B%20DROP%20TABLE%20users%3B--",
                headers=headers,
            )
            assert sq_search.status_code == 200

            # 3. Verify no secret leakage in user profile response
            me_resp = await api_client.get("/api/v1/users/me", headers=headers)
            assert me_resp.status_code == 200
            me_text = me_resp.text
            assert "NEVERLEAKHASH" not in me_text
            assert settings.jwt_secret_key not in me_text
            assert settings.demo_db_readonly_password not in me_text
            assert "Traceback" not in me_text
    finally:
        app.dependency_overrides.clear()


def test_unauthorized_background_worker_tampered_workspace_blocked() -> None:
    session = MagicMock()
    session.info = {}
    session.in_transaction = lambda: False
    # Simulate RLS returning None when workspace_id mismatches the QueryRun's workspace_id
    session.scalar.return_value = None

    @contextmanager
    def _ctx():
        yield session

    with patch("app.workers.tasks.get_sync_app_session", _ctx):
        res = analyze_query_task.run(str(uuid.uuid4()), str(uuid.uuid4()))
    assert res["status"] == "missing"

    bad_ws = analyze_query_task.run(str(uuid.uuid4()), "not-a-valid-uuid")
    assert bad_ws["status"] == "invalid_workspace_id"

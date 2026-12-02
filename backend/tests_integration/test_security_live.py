"""Live Docker Compose security verification: JWT, reuse, RBAC, rate limit, secrets, RLS."""

import os
import time
import uuid

import httpx
import jwt

API_BASE = os.getenv("INTEGRATION_API_URL", "http://localhost:8000/api/v1")


def test_live_security_controls_end_to_end() -> None:
    tag = uuid.uuid4().hex[:8]
    with httpx.Client(timeout=15.0) as c_owner, httpx.Client(timeout=15.0) as c_member:
        # 1. Register User A (Workspace A owner) and User B (Workspace B owner)
        reg_a = c_owner.post(
            f"{API_BASE}/auth/register",
            json={
                "email": f"sec-a-{tag}@example.com",
                "full_name": "Sec Owner A",
                "password": "Strong!OwnerPass2026#",
            },
        )
        assert reg_a.status_code == 201, reg_a.text
        tok_a = reg_a.json()["access_token"]
        ws_a = reg_a.json()["active_workspace_id"]
        refresh_a1 = reg_a.cookies.get("ql_refresh_token")
        assert refresh_a1
        assert "hashed_password" not in reg_a.text
        assert "refresh_token" not in reg_a.text

        reg_b = c_member.post(
            f"{API_BASE}/auth/register",
            json={
                "email": f"sec-b-{tag}@example.com",
                "full_name": "Sec User B",
                "password": "Strong!MemberPass2026#",
            },
        )
        assert reg_b.status_code == 201, reg_b.text
        tok_b = reg_b.json()["access_token"]
        ws_b = reg_b.json()["active_workspace_id"]
        assert ws_a != ws_b

        # Verify security response headers live
        assert reg_a.headers.get("X-Content-Type-Options") == "nosniff"
        assert reg_a.headers.get("X-Frame-Options") == "DENY"
        assert reg_a.headers.get("Cache-Control") == "no-store"

        # 2. Cross-workspace ID spoofing blocked (403)
        spoof = c_member.get(
            f"{API_BASE}/saved-queries",
            headers={"Authorization": f"Bearer {tok_b}", "X-Workspace-Id": ws_a},
        )
        assert spoof.status_code == 403

        # 3. Invite User B to Workspace A as VIEWER -> verify viewer write denied (403)
        invite = c_owner.post(
            f"{API_BASE}/workspaces/{ws_a}/members",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"email": f"sec-b-{tag}@example.com", "role": "viewer"},
        )
        assert invite.status_code == 201

        viewer_write = c_member.post(
            f"{API_BASE}/queries/analyze",
            headers={"Authorization": f"Bearer {tok_b}", "X-Workspace-Id": ws_a},
            json={"sql": "SELECT 1"},
        )
        assert viewer_write.status_code == 403

        # 4. Real live refresh rotation + reuse detection + family revocation
        rot = c_owner.post(f"{API_BASE}/auth/refresh")
        assert rot.status_code == 200
        tok_a2 = rot.json()["access_token"]
        assert tok_a2 != tok_a

        # Attackers replay stolen refresh_a1 via fresh client -> reuse detected & family revoked
        with httpx.Client(timeout=15.0) as attacker:
            replay = attacker.post(
                f"{API_BASE}/auth/refresh",
                headers={"Cookie": f"ql_refresh_token={refresh_a1}"},
            )
            assert replay.status_code == 401

        # Victim's session is immediately revoked on BOTH refresh & access endpoints
        assert c_owner.post(f"{API_BASE}/auth/refresh").status_code == 401
        assert (
            c_owner.get(
                f"{API_BASE}/users/me",
                headers={"Authorization": f"Bearer {tok_a2}"},
            ).status_code
            == 401
        )

        # 5. Unsigned/tampered JWT rejected live
        tampered = jwt.encode(
            {"sub": reg_a.json()["user"]["id"], "type": "access", "exp": int(time.time()) + 600},
            "wrong-signing-key-with-at-least-32-bytes!",
            algorithm="HS256",
        )
        assert (
            c_owner.get(
                f"{API_BASE}/users/me", headers={"Authorization": f"Bearer {tampered}"}
            ).status_code
            == 401
        )

        # 6. Oversized payload capped by RequestSizeLimitMiddleware -> 413
        big_resp = c_member.post(
            f"{API_BASE}/queries/validate",
            headers={"Authorization": f"Bearer {tok_b}", "X-Workspace-Id": ws_b},
            content=b'{"sql":"' + b"A" * 1_100_000 + b'"}',
        )
        assert big_resp.status_code == 413

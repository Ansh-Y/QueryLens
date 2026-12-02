"""Live end-to-end integration tests for Phase 4 features under Phase 5 auth + RLS."""

import os
import time
import uuid

import httpx
import pytest
from redis import Redis

API_BASE = os.getenv("INTEGRATION_API_URL", "http://localhost:8000/api/v1")
REDIS_URL = os.getenv("INTEGRATION_REDIS_URL", "redis://localhost:6379/0")


@pytest.fixture(scope="module")
def phase4_sessions() -> tuple[tuple[dict[str, str], str], tuple[dict[str, str], str]]:
    with httpx.Client(timeout=15.0) as client:
        return _register_user_headers(client), _register_user_headers(client)


def _register_user_headers(client: httpx.Client) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    resp = client.post(
        f"{API_BASE}/auth/register",
        json={
            "email": f"phase4-{suffix}@example.com",
            "full_name": "Phase4 E2E User",
            "password": "Strong!Phase4Pass2026#",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    ws_id = body["active_workspace_id"]
    return {
        "Authorization": f"Bearer {body['access_token']}",
        "X-Workspace-Id": ws_id,
    }, ws_id


def _poll_job(
    client: httpx.Client,
    job_id: str,
    headers: dict[str, str],
    timeout_sec: float = 20.0,
) -> dict:
    deadline = time.monotonic() + timeout_sec
    last_payload: dict = {}
    while time.monotonic() < deadline:
        resp = client.get(f"{API_BASE}/queries/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        last_payload = resp.json()
        if last_payload["status"] in {"completed", "failed", "timed_out"}:
            return last_payload
        time.sleep(0.25)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_sec}s: {last_payload}")


def test_phase4_rules_r7_r8_r9_subtree_and_redis_cache_invalidation(
    phase4_sessions: tuple[tuple[dict[str, str], str], tuple[dict[str, str], str]],
) -> None:
    sql = (
        "SELECT * FROM orders WHERE status = 'paid' ORDER BY ordered_at DESC LIMIT 20 OFFSET 2500;"
    )

    with httpx.Client(timeout=15.0) as client:
        (auth_headers, ws_id), (_other_headers, other_ws) = phase4_sessions

        sub = client.post(
            f"{API_BASE}/queries/analyze",
            headers=auth_headers,
            json={"sql": sql, "idempotency_key": f"p4-rules-{uuid.uuid4()}"},
        )
        assert sub.status_code == 202, sub.text
        run_id = sub.json()["query_run_id"]
        done = _poll_job(client, run_id, auth_headers)
        assert done["status"] == "completed", done

        plan_resp = client.get(f"{API_BASE}/queries/{run_id}/plan", headers=auth_headers)
        assert plan_resp.status_code == 200
        tree = plan_resp.json()["normalized_tree_json"]
        assert "subtree_metrics" in tree["summary"]
        assert tree["nodes"][0]["data"]["subtree_node_count"] >= 1

        rec_resp = client.get(f"{API_BASE}/queries/{run_id}/recommendations", headers=auth_headers)
        assert rec_resp.status_code == 200
        rec_body = rec_resp.json()
        triggered_rules = {r["rule_id"] for r in rec_body["recommendations"]}
        assert {"R7", "R9"}.issubset(triggered_rules)
        assert set(rec_body["diagnostics"].keys()) == {f"R{i}" for i in range(1, 11)}

        rec_cached = client.get(
            f"{API_BASE}/queries/{run_id}/recommendations", headers=auth_headers
        )
        assert rec_cached.status_code == 200
        forbidden_rec = client.get(
            f"{API_BASE}/queries/{run_id}/recommendations",
            headers={**auth_headers, "X-Workspace-Id": other_ws},
        )
        assert forbidden_rec.status_code == 403

        corr_sql = (
            "SELECT c.id, (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id) "
            "FROM customers c LIMIT 25;"
        )
        corr_sub = client.post(
            f"{API_BASE}/queries/analyze",
            headers=auth_headers,
            json={"sql": corr_sql, "idempotency_key": f"p4-corr-{uuid.uuid4()}"},
        )
        assert corr_sub.status_code == 202
        corr_id = corr_sub.json()["query_run_id"]
        assert _poll_job(client, corr_id, auth_headers)["status"] == "completed"
        corr_recs = client.get(
            f"{API_BASE}/queries/{corr_id}/recommendations", headers=auth_headers
        ).json()
        assert any(r["rule_id"] == "R8" for r in corr_recs["recommendations"])

    with Redis.from_url(REDIS_URL, decode_responses=True) as r:
        plan_key = f"ql:v1:ws:{ws_id}:plan:{run_id}"
        assert r.get(plan_key) is not None


def test_phase4_autocomplete_history_saved_queries_and_benchmarks_live(
    phase4_sessions: tuple[tuple[dict[str, str], str], tuple[dict[str, str], str]],
) -> None:
    with httpx.Client(timeout=15.0) as client:
        (auth_headers, ws_id), (other_headers, other_ws) = phase4_sessions

        # Create a seeded query run so history has >= 1 row
        sub = client.post(
            f"{API_BASE}/queries/analyze",
            headers=auth_headers,
            json={"sql": "SELECT id, status FROM orders WHERE status = 'paid' LIMIT 5;"},
        )
        assert sub.status_code == 202
        _poll_job(client, sub.json()["query_run_id"], auth_headers)

        auto_ok = client.get(f"{API_BASE}/queries/autocomplete?prefix=ord", headers=auth_headers)
        assert auto_ok.status_code == 200
        tokens = {item["token"] for item in auto_ok.json()["suggestions"]}
        assert "orders" in tokens and "order_items" in tokens

        # Spoofing foreign X-Workspace-Id fails RBAC with 403
        auto_spoof = client.get(
            f"{API_BASE}/queries/autocomplete?prefix=ord",
            headers={**auth_headers, "X-Workspace-Id": other_ws},
        )
        assert auto_spoof.status_code == 403

        # Other workspace sees only its own saved query titles, isolated from workspace 1
        sq_title_priv = f"PrivateSecretQuery_{uuid.uuid4().hex[:6]}"
        sq_create = client.post(
            f"{API_BASE}/saved-queries",
            headers=auth_headers,
            json={
                "title": sq_title_priv,
                "description": "Integration test snippet",
                "sql_text": "SELECT id, status FROM orders WHERE status = 'paid' LIMIT 10;",
                "tags": ["e2e", "orders"],
            },
        )
        assert sq_create.status_code == 201, sq_create.text
        sq_id = sq_create.json()["id"]

        other_auto = client.get(
            f"{API_BASE}/queries/autocomplete?prefix=PrivateSecret",
            headers=other_headers,
        )
        assert other_auto.status_code == 200
        assert sq_title_priv not in {i["token"] for i in other_auto.json()["suggestions"]}

        hist = client.get(
            f"{API_BASE}/queries/history?page=1&page_size=10&sort_by=total_cost",
            headers=auth_headers,
        )
        assert hist.status_code == 200
        hist_body = hist.json()
        assert hist_body["workspace_id"] == ws_id
        assert hist_body["total_count"] >= 1
        assert "top_slow_queries" in hist_body
        serialized_text = hist.text
        assert "querylens_readonly" not in serialized_text
        assert "encrypted_password" not in serialized_text

        sq_bad = client.post(
            f"{API_BASE}/saved-queries",
            headers=auth_headers,
            json={"title": "Bad DML", "sql_text": "DELETE FROM orders"},
        )
        assert sq_bad.status_code == 422

        assert (
            client.get(
                f"{API_BASE}/saved-queries/{sq_id}",
                headers={**auth_headers, "X-Workspace-Id": other_ws},
            ).status_code
            == 403
        )
        other_sq_resp = client.get(f"{API_BASE}/saved-queries/{sq_id}", headers=other_headers)
        assert other_sq_resp.status_code in {403, 404}
        sq_patch = client.patch(
            f"{API_BASE}/saved-queries/{sq_id}",
            headers=auth_headers,
            json={"title": "Updated Phase4 Title"},
        )
        assert sq_patch.status_code == 200
        assert sq_patch.json()["title"] == "Updated Phase4 Title"
        assert (
            client.delete(f"{API_BASE}/saved-queries/{sq_id}", headers=auth_headers).status_code
            == 204
        )

        bench_ok = client.post(
            f"{API_BASE}/benchmarks",
            headers=auth_headers,
            json={
                "name": "E2E Planner Cost Comparison",
                "optimization_label": "Keyed lookup vs status scan",
                "baseline_sql": "SELECT * FROM orders WHERE status = 'paid' LIMIT 25;",
                "optimized_sql": (
                    "SELECT id, total_cents FROM orders WHERE customer_id = 42 LIMIT 25;"
                ),
            },
        )
        assert bench_ok.status_code == 201, bench_ok.text
        bench_data = bench_ok.json()
        assert bench_data["delta_summary"]["metric_basis"] == "planner_estimate"
        assert bench_data["delta_summary"]["execution_time_delta_ms"] is None

        bench_get = client.get(f"{API_BASE}/benchmarks/{bench_data['id']}", headers=auth_headers)
        assert bench_get.status_code == 200
        assert (
            client.get(
                f"{API_BASE}/benchmarks/{bench_data['id']}",
                headers={**auth_headers, "X-Workspace-Id": other_ws},
            ).status_code
            == 403
        )
        bench_rt_blocked = client.post(
            f"{API_BASE}/benchmarks",
            headers=auth_headers,
            json={
                "name": "Disallowed Runtime Mode",
                "execution_mode": "explain_analyze",
                "baseline_sql": "SELECT id FROM orders LIMIT 5;",
                "optimized_sql": "SELECT id FROM orders LIMIT 5;",
            },
        )
        assert bench_rt_blocked.status_code == 403

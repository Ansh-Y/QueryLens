"""End-to-end integration tests verifying authenticated API -> Celery -> PG EXPLAIN -> RLS DB."""

import os
import time
import uuid

import httpx
import psycopg
import pytest

API_BASE = os.getenv("INTEGRATION_API_URL", "http://localhost:8000/api/v1")
DEMO_HOST = os.getenv("INTEGRATION_DEMO_DB_HOST", "localhost")
DEMO_PORT = int(os.getenv("INTEGRATION_DEMO_DB_PORT", "5433"))
DEMO_NAME = os.getenv("DEMO_DB_NAME", "querylens_demo")
DEMO_USER = os.getenv("DEMO_DB_READONLY_USER", "querylens_readonly")
DEMO_PASSWORD = os.getenv("DEMO_DB_READONLY_PASSWORD", "")


@pytest.fixture(scope="module")
def vertical_slice_sessions() -> tuple[tuple[dict[str, str], str], tuple[dict[str, str], str]]:
    with httpx.Client(timeout=15.0) as client:
        return _register_test_session(client), _register_test_session(client)


def _register_test_session(client: httpx.Client) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    resp = client.post(
        f"{API_BASE}/auth/register",
        json={
            "email": f"vslice-{suffix}@example.com",
            "full_name": "Vertical Slice Tester",
            "password": "Strong!VSlicePass2026#",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    ws_id = body["active_workspace_id"]
    headers = {
        "Authorization": f"Bearer {body['access_token']}",
        "X-Workspace-Id": ws_id,
    }
    return headers, ws_id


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


def test_demo_database_has_expected_dataset_rows() -> None:
    assert DEMO_PASSWORD, "DEMO_DB_READONLY_PASSWORD must be set for integration tests."
    expect_benchmark = os.getenv("EXPECT_BENCHMARK_DATASET", "1") == "1"
    with (
        psycopg.connect(
            host=DEMO_HOST,
            port=DEMO_PORT,
            dbname=DEMO_NAME,
            user=DEMO_USER,
            password=DEMO_PASSWORD,
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            """
            SELECT
                (SELECT count(*) FROM customers),
                (SELECT count(*) FROM products),
                (SELECT count(*) FROM orders),
                (SELECT count(*) FROM order_items)
            """
        )
        counts = cur.fetchone()
    if expect_benchmark:
        assert counts == (50000, 20000, 100000, 500000)
    else:
        assert counts is not None and all(c > 0 for c in counts)


@pytest.mark.parametrize(
    ("sql", "expected_node_type"),
    [
        (
            "SELECT id, customer_id, total_cents FROM orders "
            "WHERE status = 'paid' ORDER BY total_cents DESC LIMIT 25;",
            "Seq Scan",
        ),
        (
            "SELECT id, email, full_name, tier FROM customers "
            "WHERE email = 'customer_42@example.com';",
            "Index Scan",
        ),
        (
            "SELECT o.id, o.total_cents, oi.product_id, oi.quantity "
            "FROM orders o JOIN order_items oi ON oi.order_id = o.id "
            "WHERE o.customer_id = 42;",
            "Nested Loop",
        ),
        (
            "SELECT c.country_code, COUNT(o.id) AS order_count, "
            "SUM(o.total_cents) AS revenue_cents "
            "FROM customers c JOIN orders o ON o.customer_id = c.id "
            "WHERE c.tier = 'enterprise' GROUP BY c.country_code "
            "ORDER BY revenue_cents DESC;",
            "Hash Join",
        ),
        (
            "SELECT category, COUNT(*) AS product_count, "
            "AVG(unit_price_cents) AS avg_price "
            "FROM products WHERE is_active = TRUE GROUP BY category "
            "ORDER BY product_count DESC;",
            "Aggregate",
        ),
        (
            "WITH top_customers AS ("
            "SELECT customer_id, SUM(total_cents) AS spend "
            "FROM orders GROUP BY customer_id HAVING SUM(total_cents) > 500000"
            ") SELECT c.email, t.spend FROM customers c "
            "JOIN top_customers t ON t.customer_id = c.id "
            "ORDER BY t.spend DESC LIMIT 20;",
            "Sort",
        ),
    ],
)
def test_end_to_end_sql_analysis_vertical_slice(
    sql: str,
    expected_node_type: str,
    vertical_slice_sessions: tuple[tuple[dict[str, str], str], tuple[dict[str, str], str]],
) -> None:
    with httpx.Client(timeout=15.0) as client:
        (auth_headers, _ws_id), (other_headers, other_ws_id) = vertical_slice_sessions

        conn_resp = client.get(f"{API_BASE}/connections", headers=auth_headers)
        assert conn_resp.status_code == 200
        connections = conn_resp.json()
        assert len(connections) >= 1
        assert "encrypted_password" not in connections[0]
        connection_id = connections[0]["id"]

        val_resp = client.post(
            f"{API_BASE}/queries/validate",
            headers=auth_headers,
            json={"sql": sql},
        )
        assert val_resp.status_code == 200
        assert val_resp.json()["is_valid"] is True

        idem_key = f"e2e-{uuid.uuid4()}"
        analyze_resp = client.post(
            f"{API_BASE}/queries/analyze",
            headers={**auth_headers, "Idempotency-Key": idem_key},
            json={"sql": sql, "connection_id": connection_id},
        )
        assert analyze_resp.status_code == 202, analyze_resp.text
        job_id = analyze_resp.json()["job_id"]

        dup_resp = client.post(
            f"{API_BASE}/queries/analyze",
            headers={**auth_headers, "Idempotency-Key": idem_key},
            json={"sql": sql, "connection_id": connection_id},
        )
        assert dup_resp.status_code == 202
        assert dup_resp.json()["job_id"] == job_id

        final_job = _poll_job(client, job_id, auth_headers)
        assert final_job["status"] == "completed", final_job
        assert final_job["has_plan"] is True
        assert final_job["planning_time_ms"] is not None
        assert final_job["total_cost"] is not None

        plan_resp = client.get(f"{API_BASE}/queries/{job_id}/plan", headers=auth_headers)
        assert plan_resp.status_code == 200, plan_resp.text
        plan_body = plan_resp.json()
        assert plan_body["node_count"] >= 1
        assert plan_body["sql_fingerprint"] is not None
        assert len(plan_body["sql_fingerprint"]) == 64
        node_types = [n["data"]["node_type"] for n in plan_body["normalized_tree_json"]["nodes"]]
        assert expected_node_type in node_types, f"Expected {expected_node_type} in {node_types}"

        recs_resp = client.get(f"{API_BASE}/queries/{job_id}/recommendations", headers=auth_headers)
        assert recs_resp.status_code == 200, recs_resp.text
        recs_body = recs_resp.json()
        assert recs_body["query_run_id"] == job_id
        assert recs_body["diagnostics"]["R3"]["status"] == "insufficient_evidence"
        assert recs_body["diagnostics"]["R5"]["status"] == "insufficient_evidence"

        # Workspace isolation & RLS cross-tenant denial check
        foreign_ws_resp = client.get(
            f"{API_BASE}/queries/{job_id}/recommendations",
            headers={**auth_headers, "X-Workspace-Id": other_ws_id},
        )
        assert foreign_ws_resp.status_code == 403

        # Other user in their own workspace cannot view user 1's query run (RLS returns 404/403)
        other_user_resp = client.get(
            f"{API_BASE}/queries/{job_id}/recommendations",
            headers=other_headers,
        )
        assert other_user_resp.status_code in {403, 404}


def test_end_to_end_recommendations_and_fingerprint_equivalence(
    vertical_slice_sessions: tuple[tuple[dict[str, str], str], tuple[dict[str, str], str]],
) -> None:
    with httpx.Client(timeout=15.0) as client:
        (auth_headers, _), _other = vertical_slice_sessions

        slow_sql = (
            "SELECT id, customer_id, total_cents FROM orders "
            "WHERE status = 'paid' ORDER BY total_cents DESC LIMIT 25;"
        )
        submit_slow = client.post(
            f"{API_BASE}/queries/analyze",
            headers=auth_headers,
            json={"sql": slow_sql},
        )
        assert submit_slow.status_code == 202
        slow_job = submit_slow.json()["job_id"]
        assert _poll_job(client, slow_job, auth_headers)["status"] == "completed"

        slow_recs = client.get(
            f"{API_BASE}/queries/{slow_job}/recommendations", headers=auth_headers
        ).json()
        rule_ids = {r["rule_id"] for r in slow_recs["recommendations"]}
        assert "R1" in rule_ids
        assert "R2" in rule_ids

        fast_sql = "SELECT id, email FROM customers WHERE email = 'customer_42@example.com';"
        submit_fast = client.post(
            f"{API_BASE}/queries/analyze",
            headers=auth_headers,
            json={"sql": fast_sql},
        )
        assert submit_fast.status_code == 202
        fast_job = submit_fast.json()["job_id"]
        assert _poll_job(client, fast_job, auth_headers)["status"] == "completed"

        fast_recs = client.get(
            f"{API_BASE}/queries/{fast_job}/recommendations", headers=auth_headers
        ).json()
        assert fast_recs["total_count"] == 0
        assert fast_recs["recommendations"] == []

        fp_a = client.post(
            f"{API_BASE}/queries/validate",
            headers=auth_headers,
            json={"sql": "SELECT id FROM orders WHERE customer_id = 100"},
        ).json()["sql_fingerprint"]
        fp_b = client.post(
            f"{API_BASE}/queries/validate",
            headers=auth_headers,
            json={"sql": "select id from orders where customer_id = 200 -- diff literal"},
        ).json()["sql_fingerprint"]
        assert fp_a == fp_b and len(fp_a) == 64


def test_end_to_end_rejects_unsafe_sql_and_handles_missing_table_failure(
    vertical_slice_sessions: tuple[tuple[dict[str, str], str], tuple[dict[str, str], str]],
) -> None:
    with httpx.Client(timeout=15.0) as client:
        (auth_headers, _), _other = vertical_slice_sessions

        for unsafe_sql in [
            "DELETE FROM orders WHERE id = 1",
            "SELECT 1; DROP TABLE orders;",
            "SELECT pg_sleep(5)",
            "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
        ]:
            resp = client.post(
                f"{API_BASE}/queries/analyze",
                headers=auth_headers,
                json={"sql": unsafe_sql},
            )
            assert resp.status_code == 422, f"Expected 422 for {unsafe_sql}, got {resp.status_code}"

        missing_resp = client.post(
            f"{API_BASE}/queries/analyze",
            headers=auth_headers,
            json={"sql": "SELECT * FROM table_that_does_not_exist_999"},
        )
        assert missing_resp.status_code == 202
        job_id = missing_resp.json()["job_id"]

        final_job = _poll_job(client, job_id, auth_headers)
        assert final_job["status"] == "failed"
        assert "table_that_does_not_exist_999" in (final_job["error_message"] or "")

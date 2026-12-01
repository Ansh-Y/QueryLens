"""End-to-end integration tests verifying live API -> Celery -> PostgreSQL EXPLAIN -> App DB."""

import os
import time
import uuid

import httpx
import psycopg
import pytest

API_BASE = os.getenv("INTEGRATION_API_URL", "http://localhost:8000/api/v1")
DEMO_HOST = os.getenv("DEMO_DB_HOST", "localhost")
DEMO_PORT = int(os.getenv("DEMO_DB_PORT", "5433"))
DEMO_NAME = os.getenv("DEMO_DB_NAME", "querylens_demo")
DEMO_USER = os.getenv("DEMO_DB_READONLY_USER", "querylens_readonly")
DEMO_PASSWORD = os.getenv("DEMO_DB_READONLY_PASSWORD", "")


def _poll_job(client: httpx.Client, job_id: str, timeout_sec: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout_sec
    last_payload: dict = {}
    while time.monotonic() < deadline:
        resp = client.get(f"{API_BASE}/queries/jobs/{job_id}")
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
def test_end_to_end_sql_analysis_vertical_slice(sql: str, expected_node_type: str) -> None:
    with httpx.Client(timeout=15.0) as client:
        conn_resp = client.get(f"{API_BASE}/connections")
        assert conn_resp.status_code == 200
        connections = conn_resp.json()
        assert len(connections) >= 1
        assert "encrypted_password" not in connections[0]
        connection_id = connections[0]["id"]

        val_resp = client.post(f"{API_BASE}/queries/validate", json={"sql": sql})
        assert val_resp.status_code == 200
        assert val_resp.json()["is_valid"] is True

        idem_key = f"e2e-{uuid.uuid4()}"
        analyze_resp = client.post(
            f"{API_BASE}/queries/analyze",
            headers={"Idempotency-Key": idem_key},
            json={"sql": sql, "connection_id": connection_id},
        )
        assert analyze_resp.status_code == 202, analyze_resp.text
        job_id = analyze_resp.json()["job_id"]

        # Duplicate idempotency key returns same job ID
        dup_resp = client.post(
            f"{API_BASE}/queries/analyze",
            headers={"Idempotency-Key": idem_key},
            json={"sql": sql, "connection_id": connection_id},
        )
        assert dup_resp.status_code == 202
        assert dup_resp.json()["job_id"] == job_id

        final_job = _poll_job(client, job_id)
        assert final_job["status"] == "completed", final_job
        assert final_job["has_plan"] is True
        assert final_job["planning_time_ms"] is not None
        assert final_job["total_cost"] is not None

        plan_resp = client.get(f"{API_BASE}/queries/{job_id}/plan")
        assert plan_resp.status_code == 200, plan_resp.text
        plan_body = plan_resp.json()
        assert plan_body["node_count"] >= 1
        node_types = [n["data"]["node_type"] for n in plan_body["normalized_tree_json"]["nodes"]]
        assert expected_node_type in node_types, f"Expected {expected_node_type} in {node_types}"


def test_end_to_end_rejects_unsafe_sql_and_handles_missing_table_failure() -> None:
    with httpx.Client(timeout=15.0) as client:
        for unsafe_sql in [
            "DELETE FROM orders WHERE id = 1",
            "SELECT 1; DROP TABLE orders;",
            "SELECT pg_sleep(5)",
            "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
        ]:
            resp = client.post(f"{API_BASE}/queries/analyze", json={"sql": unsafe_sql})
            assert resp.status_code == 422, f"Expected 422 for {unsafe_sql}, got {resp.status_code}"

        missing_resp = client.post(
            f"{API_BASE}/queries/analyze",
            json={"sql": "SELECT * FROM table_that_does_not_exist_999"},
        )
        assert missing_resp.status_code == 202
        job_id = missing_resp.json()["job_id"]

        final_job = _poll_job(client, job_id)
        assert final_job["status"] == "failed"
        assert "table_that_does_not_exist_999" in (final_job["error_message"] or "")

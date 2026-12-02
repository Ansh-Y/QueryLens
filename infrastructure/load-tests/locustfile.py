"""Controlled Locust load test covering QueryLens API workflows.

Exercises:
    - GET /api/v1/health
    - POST /api/v1/queries/validate
    - POST /api/v1/queries/analyze
    - GET /api/v1/queries/jobs/{id}
    - GET /api/v1/queries/{id}/recommendations
    - GET /api/v1/queries/history
"""

import time

from locust import HttpUser, between, task

CONTROLLED_SELECT_QUERIES = [
    "SELECT id, customer_id, total_cents FROM orders WHERE status = 'paid' ORDER BY total_cents DESC LIMIT 25;",
    "SELECT id, email, tier FROM customers WHERE email = 'customer_42@example.com';",
    "SELECT o.id, oi.product_id, oi.quantity FROM orders o JOIN order_items oi ON oi.order_id = o.id WHERE o.customer_id = 42;",
    "SELECT c.country_code, COUNT(o.id) FROM customers c JOIN orders o ON o.customer_id = c.id WHERE c.tier = 'enterprise' GROUP BY c.country_code LIMIT 20;",
]


class QueryLensUser(HttpUser):
    """Simulated QueryLens user running safe controlled read-only SQL workloads."""

    wait_time = between(0.1, 0.4)

    def on_start(self) -> None:
        self._query_index = 0
        self._recent_completed_ids: list[str] = []

    def _next_sql(self) -> str:
        sql = CONTROLLED_SELECT_QUERIES[
            self._query_index % len(CONTROLLED_SELECT_QUERIES)
        ]
        self._query_index += 1
        return sql

    @task(4)
    def check_health(self) -> None:
        self.client.get("/api/v1/health", name="GET /api/v1/health")

    @task(5)
    def validate_sql(self) -> None:
        sql = self._next_sql()
        with self.client.post(
            "/api/v1/queries/validate",
            json={"sql": sql},
            name="POST /api/v1/queries/validate",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200 or not resp.json().get("is_valid"):
                resp.failure(f"Validation unexpected response: {resp.status_code}")

    @task(3)
    def query_history(self) -> None:
        with self.client.get(
            "/api/v1/queries/history?page=1&page_size=15",
            name="GET /api/v1/queries/history",
            catch_response=True,
        ) as resp:
            if resp.status_code != 200:
                resp.failure(f"History error: {resp.status_code}")

    @task(2)
    def submit_poll_and_fetch_recommendations(self) -> None:
        sql = self._next_sql()
        with self.client.post(
            "/api/v1/queries/analyze",
            json={"sql": sql},
            name="POST /api/v1/queries/analyze",
            catch_response=True,
        ) as analyze_resp:
            if analyze_resp.status_code != 202:
                analyze_resp.failure(f"Analyze failed: {analyze_resp.status_code}")
                return
            job_id = analyze_resp.json().get("job_id")
            if not job_id:
                analyze_resp.failure("Missing job_id")
                return

        deadline = time.monotonic() + 8.0
        completed = False
        while time.monotonic() < deadline:
            with self.client.get(
                f"/api/v1/queries/jobs/{job_id}",
                name="GET /api/v1/queries/jobs/{id}",
                catch_response=True,
            ) as poll_resp:
                if poll_resp.status_code != 200:
                    poll_resp.failure(f"Poll status HTTP {poll_resp.status_code}")
                    return
                status_val = poll_resp.json().get("status")
                if status_val == "completed":
                    completed = True
                    self._recent_completed_ids.append(job_id)
                    self._recent_completed_ids = self._recent_completed_ids[-20:]
                    break
                if status_val in {"failed", "timed_out"}:
                    poll_resp.failure(f"Job ended with status={status_val}")
                    return
            time.sleep(0.2)

        if completed:
            with self.client.get(
                f"/api/v1/queries/{job_id}/recommendations",
                name="GET /api/v1/queries/{id}/recommendations",
                catch_response=True,
            ) as rec_resp:
                if rec_resp.status_code != 200:
                    rec_resp.failure(f"Recommendations failed: {rec_resp.status_code}")

    @task(2)
    def fetch_recommendations_cached(self) -> None:
        if not self._recent_completed_ids:
            return
        run_id = self._recent_completed_ids[0]
        self.client.get(
            f"/api/v1/queries/{run_id}/recommendations",
            name="GET /api/v1/queries/{id}/recommendations",
        )

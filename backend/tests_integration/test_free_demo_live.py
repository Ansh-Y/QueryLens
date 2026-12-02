"""Live PostgreSQL E2E test for $0/month free_demo mode (no Celery worker, Redis disabled)."""

import concurrent.futures
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import psycopg
from cryptography.fernet import Fernet
from dotenv import load_dotenv

from app.workers.tasks import FreeDemoCancellationToken

load_dotenv()

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_free_demo_mode_end_to_end_without_celery_or_redis() -> None:
    port = _pick_free_port()
    base_url = f"http://127.0.0.1:{port}"
    api_url = f"{base_url}/api/v1"

    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "staging",
            "APP_DB_HOST": os.getenv("INTEGRATION_APP_DB_HOST", "localhost"),
            "APP_DB_PORT": os.getenv("APP_DB_PORT", "5432"),
            "APP_DB_NAME": os.getenv("APP_DB_NAME", "querylens_app"),
            "APP_DB_USER": os.getenv("APP_DB_USER", "querylens"),
            "APP_RUNTIME_DB_USER": os.getenv("APP_RUNTIME_DB_USER", "querylens_runtime"),
            "DEMO_DB_HOST": os.getenv("INTEGRATION_DEMO_DB_HOST", "localhost"),
            "DEMO_DB_PORT": os.getenv("INTEGRATION_DEMO_DB_PORT", "5433"),
            "DEMO_DB_NAME": os.getenv("DEMO_DB_NAME", "querylens_demo"),
            "DEMO_DB_READONLY_USER": os.getenv("DEMO_DB_READONLY_USER", "querylens_readonly"),
            "ALLOWED_TARGET_HOSTS": os.getenv(
                "INTEGRATION_DEMO_DB_HOST", "localhost,demo-postgres,127.0.0.1"
            ),
            "QUERY_EXECUTION_MODE": "free_demo",
            "CELERY_ENABLED": "false",
            "REDIS_ENABLED": "false",
            "REDIS_URL": "",
            "RATE_LIMIT_ENABLED": "true",
            "RATE_LIMIT_IN_MEMORY_FALLBACK": "true",
            "CORS_ORIGINS": "http://127.0.0.1:5173",
            "COOKIE_SECURE": "false",
            "COOKIE_SAMESITE": "lax",
            "CREDENTIAL_ENCRYPTION_KEY": os.getenv(
                "CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8")
            ),
            "JWT_SECRET_KEY": os.getenv(
                "JWT_SECRET_KEY", "FreeDemoLiveIntegrationTestSecretKeyAtLeast32B!"
            ),
            "APP_DATABASE_URL": "",
            "APP_RUNTIME_DATABASE_URL": "",
            "DEMO_DATABASE_URL": "",
        }
    )

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--app-dir",
            str(BACKEND_DIR),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        ready_data = None
        with httpx.Client(timeout=10.0) as client:
            for _ in range(40):
                try:
                    resp = client.get(f"{api_url}/health/ready")
                    if resp.status_code == 200:
                        ready_data = resp.json()
                        break
                except httpx.RequestError:
                    pass
                time.sleep(0.25)

            assert ready_data is not None, "free_demo API server failed to become ready."
            assert ready_data["status"] == "ready"
            assert ready_data["checks"]["app_db"]["status"] == "up"
            assert ready_data["checks"]["demo_db"]["status"] == "up"
            assert ready_data["checks"]["redis"]["status"] == "disabled"

            worker_resp = client.get(f"{api_url}/health/worker")
            assert worker_resp.status_code == 200
            assert worker_resp.json()["status"] == "disabled"
            assert worker_resp.json()["mode"] == "free_demo"

            # Guided demo flow end-to-end without Celery worker or Redis
            demo_resp = client.post(f"{api_url}/auth/demo")
            assert demo_resp.status_code == 201, demo_resp.text
            demo_body = demo_resp.json()
            tok = demo_body["access_token"]
            ws_id = demo_body["active_workspace_id"]
            assert demo_body["user"]["workspaces"][0]["role"] == "member"
            headers = {"Authorization": f"Bearer {tok}", "X-Workspace-Id": ws_id}

            # Verify malicious Origin CSRF on cookie refresh is rejected with 403
            csrf_block = client.post(
                f"{api_url}/auth/refresh",
                headers={"Origin": "https://evil.example.com"},
            )
            assert csrf_block.status_code == 403

            # Legitimate refresh works
            rot_resp = client.post(f"{api_url}/auth/refresh")
            assert rot_resp.status_code == 200
            tok = rot_resp.json()["access_token"]
            headers = {"Authorization": f"Bearer {tok}", "X-Workspace-Id": ws_id}

            # Inline SQL validation + EXPLAIN analysis without Celery
            analyze_resp = client.post(
                f"{api_url}/queries/analyze",
                headers=headers,
                json={
                    "sql": (
                        "SELECT id, customer_id, total_cents "
                        "FROM orders WHERE status = 'paid' ORDER BY total_cents DESC LIMIT 10"
                    )
                },
            )
            assert analyze_resp.status_code == 202, analyze_resp.text
            an_data = analyze_resp.json()
            assert an_data["celery_task_id"] is None
            assert an_data["status"] == "completed"
            run_id = an_data["query_run_id"]

            plan_resp = client.get(f"{api_url}/queries/{run_id}/plan", headers=headers)
            assert plan_resp.status_code == 200
            assert plan_resp.json()["node_count"] >= 2

            recs_resp = client.get(f"{api_url}/queries/{run_id}/recommendations", headers=headers)
            assert recs_resp.status_code == 200
            assert len(recs_resp.json()["recommendations"]) >= 1

            history_resp = client.get(f"{api_url}/queries/history", headers=headers)
            assert history_resp.status_code == 200
            assert history_resp.json()["total_count"] >= 4

            # Concurrent health probes succeed cleanly alongside /queries/analyze
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                analyze_fut = pool.submit(
                    client.post,
                    f"{api_url}/queries/analyze",
                    headers=headers,
                    json={
                        "sql": (
                            "SELECT c.id, COUNT(o.id) FROM customers c "
                            "JOIN orders o ON o.customer_id = c.id GROUP BY c.id LIMIT 20"
                        )
                    },
                )
                health_futs = [pool.submit(client.get, f"{api_url}/health") for _ in range(4)]
                for hf in health_futs:
                    hr = hf.result(timeout=5.0)
                    assert hr.status_code == 200
                af = analyze_fut.result(timeout=15.0)
                assert af.status_code == 202
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_live_psycopg_cancellation_token_aborts_postgres_query_promptly() -> None:
    token = FreeDemoCancellationToken()
    entered = threading.Event()
    errors: list[Exception] = []

    def _run_slow_select() -> None:
        try:
            with psycopg.connect(
                host=os.getenv("INTEGRATION_DEMO_DB_HOST", "localhost"),
                port=int(os.getenv("INTEGRATION_DEMO_DB_PORT", "5433")),
                dbname=os.getenv("DEMO_DB_NAME", "querylens_demo"),
                user=os.getenv("DEMO_DB_READONLY_USER", "querylens_readonly"),
                password=os.getenv("DEMO_DB_READONLY_PASSWORD", "demo_readonly_pass"),
                connect_timeout=5,
                autocommit=False,
            ) as conn:
                token.set_active_connection(conn)
                try:
                    with conn.transaction(), conn.cursor() as cur:
                        entered.set()
                        cur.execute("SELECT pg_sleep(5)")
                finally:
                    token.set_active_connection(None)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t0 = time.perf_counter()
    worker = threading.Thread(target=_run_slow_select, daemon=True)
    worker.start()
    assert entered.wait(timeout=3.0)
    time.sleep(0.1)
    token.cancel()
    worker.join(timeout=3.0)
    elapsed = time.perf_counter() - t0

    assert not worker.is_alive()
    assert elapsed < 2.0, f"PostgreSQL query cancellation took too long ({elapsed:.2f}s)"
    assert any(isinstance(err, psycopg.errors.QueryCanceled) for err in errors), errors

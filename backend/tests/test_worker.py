"""Unit tests for Celery worker configuration and health ping task."""

from app.workers.celery_app import celery_app
from app.workers.tasks import ping_worker


def test_celery_app_configuration() -> None:
    assert celery_app.main == "querylens_worker"
    assert celery_app.conf.task_serializer == "json"
    assert celery_app.conf.task_acks_late is True
    assert "querylens.health.ping" in celery_app.tasks


def test_ping_worker_task_returns_ok() -> None:
    result = ping_worker()
    assert result["status"] == "ok"
    assert result["worker"] == "querylens_worker"
    assert "timestamp" in result

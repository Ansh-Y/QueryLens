"""Celery worker background tasks (Phase 1 health ping; Phase 2+ SQL analysis jobs)."""

from datetime import UTC, datetime

from app.workers.celery_app import celery_app


@celery_app.task(name="querylens.health.ping")
def ping_worker() -> dict[str, str]:
    """Verify worker liveness and UTC clock synchronization."""
    return {
        "status": "ok",
        "worker": "querylens_worker",
        "timestamp": datetime.now(UTC).isoformat(),
    }

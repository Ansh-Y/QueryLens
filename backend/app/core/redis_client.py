"""Redis client helper for readiness probes, distributed caching, and rate limiting."""

from redis.asyncio import Redis

from app.core.config import get_settings


def get_async_redis() -> Redis:
    """Create an async Redis client bound to the configured REDIS_URL."""
    settings = get_settings()
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=2.0,
        health_check_interval=30,
    )

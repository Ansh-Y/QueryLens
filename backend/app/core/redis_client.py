"""Pooled Redis client helpers with TLS (rediss://) support and per-loop isolation."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from weakref import WeakKeyDictionary

from redis.asyncio import Redis

from app.core.config import Settings, get_settings

_LOOP_POOLS: WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, Redis]] = WeakKeyDictionary()


def get_async_redis(settings: Settings | None = None) -> Redis:
    """Create an async Redis client configured with short timeouts for TLS or plaintext Redis."""
    cfg = settings or get_settings()
    return Redis.from_url(
        cfg.redis_url,
        decode_responses=True,
        socket_connect_timeout=1.5,
        socket_timeout=1.5,
        health_check_interval=30,
    )


def get_pooled_async_redis(settings: Settings | None = None) -> Redis:
    """Return a cached per-event-loop async Redis client to avoid repeated TLS handshakes."""
    cfg = settings or get_settings()
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return get_async_redis(cfg)

    url_map = _LOOP_POOLS.get(loop)
    if url_map is None:
        url_map = {}
        _LOOP_POOLS[loop] = url_map

    client = url_map.get(cfg.redis_url)
    if client is None:
        client = Redis.from_url(
            cfg.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
            health_check_interval=30,
            max_connections=10,
        )
        url_map[cfg.redis_url] = client
    return client


@asynccontextmanager
async def borrow_async_redis(settings: Settings | None = None) -> AsyncIterator[Redis]:
    """Yield a reusable pooled async Redis client without closing its shared TCP/TLS pool."""
    yield get_pooled_async_redis(settings)

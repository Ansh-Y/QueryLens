"""Atomic Redis Lua sliding-window rate limiter with configurable failure policy."""

import logging
import math
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from threading import Lock

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.redis_client import get_pooled_async_redis

logger = logging.getLogger(__name__)

# Atomic sliding-window log in Redis Lua:
# Removes entries outside [now_ms - window_ms, now_ms], checks cardinality against limit,
# and either rejects cleanly with Retry-After or records this request with unique member ID.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, '-inf', now_ms - window_ms)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if oldest and #oldest >= 2 then
        retry_ms = math.max(1000, tonumber(oldest[2]) + window_ms - now_ms)
    end
    local reset_sec = math.ceil(retry_ms / 1000)
    return {0, 0, reset_sec}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)
local remaining = math.max(0, limit - (count + 1))
local reset_sec = math.ceil(window_ms / 1000)
return {1, remaining, reset_sec}
"""


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Result of evaluating an endpoint sliding-window rate limit."""

    allowed: bool
    limit: int
    remaining: int
    reset_seconds: int
    retry_after_seconds: int
    degraded: bool = False
    backend_unavailable: bool = False


@dataclass(slots=True)
class _InMemoryWindow:
    timestamps: deque[int]
    blocked: bool = False


class RateLimitService:
    """Distributed Redis sliding-window rate limiter with single-node memory fallback."""

    _MAX_IN_MEMORY_KEYS = 5000

    def __init__(self) -> None:
        self._mem_lock = Lock()
        self._mem_windows: OrderedDict[str, _InMemoryWindow] = OrderedDict()

    def reset_in_memory(self) -> None:
        """Clear local fallback rate-limit buckets (used in tests)."""
        with self._mem_lock:
            self._mem_windows.clear()

    def _check_in_memory(
        self,
        *,
        redis_key: str,
        limit: int,
        window_seconds: int,
        degraded: bool = False,
    ) -> RateLimitDecision:
        now_ms = int(time.time() * 1000)
        window_ms = max(1000, int(window_seconds * 1000))
        cutoff = now_ms - window_ms
        with self._mem_lock:
            entry = self._mem_windows.get(redis_key)
            if entry is None:
                # Reclaim expired buckets first, then oldest unblocked buckets so flood
                # probes cannot evict actively throttled attackers from memory.
                while len(self._mem_windows) >= self._MAX_IN_MEMORY_KEYS:
                    evict_key: str | None = None
                    unblocked_key: str | None = None
                    for idx, (cand_key, cand_entry) in enumerate(self._mem_windows.items()):
                        if not cand_entry.timestamps or cand_entry.timestamps[-1] <= cutoff:
                            evict_key = cand_key
                            break
                        if unblocked_key is None and not cand_entry.blocked:
                            unblocked_key = cand_key
                        if idx >= 256 and unblocked_key is not None:
                            break
                    target_key = evict_key or unblocked_key
                    if target_key is not None:
                        del self._mem_windows[target_key]
                    else:
                        self._mem_windows.popitem(last=False)
                entry = _InMemoryWindow(timestamps=deque(), blocked=False)
                self._mem_windows[redis_key] = entry
            else:
                self._mem_windows.move_to_end(redis_key)

            bucket = entry.timestamps
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                entry.blocked = True
                retry_ms = max(1000, bucket[0] + window_ms - now_ms)
                reset_sec = max(1, math.ceil(retry_ms / 1000))
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    reset_seconds=reset_sec,
                    retry_after_seconds=reset_sec,
                    degraded=degraded,
                )
            entry.blocked = False
            bucket.append(now_ms)
            remaining = max(0, limit - len(bucket))
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=remaining,
                reset_seconds=max(1, math.ceil(window_ms / 1000)),
                retry_after_seconds=0,
                degraded=degraded,
            )

    @asynccontextmanager
    async def _redis_client(self, settings: Settings) -> AsyncIterator[Redis]:
        yield get_pooled_async_redis(settings)

    async def check_limit(
        self,
        settings: Settings,
        *,
        bucket: str,
        subject_key: str,
        limit: int,
        window_seconds: int,
        fail_closed: bool = False,
    ) -> RateLimitDecision:
        """Evaluate and consume one request slot atomically inside Redis (or local fallback)."""
        if not settings.rate_limit_enabled:
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=limit,
                reset_seconds=window_seconds,
                retry_after_seconds=0,
            )

        redis_key = f"ql:v1:rl:{bucket}:{subject_key}"
        if not settings.uses_redis:
            if settings.rate_limit_in_memory_fallback:
                return self._check_in_memory(
                    redis_key=redis_key,
                    limit=limit,
                    window_seconds=window_seconds,
                    degraded=False,
                )
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=limit,
                reset_seconds=window_seconds,
                retry_after_seconds=0,
            )

        now_ms = int(time.time() * 1000)
        window_ms = max(1000, int(window_seconds * 1000))
        member = f"{now_ms}:{uuid.uuid4().hex[:12]}"

        try:
            async with self._redis_client(settings) as client:
                raw_res = await client.eval(  # type: ignore[misc]
                    _SLIDING_WINDOW_LUA,
                    1,
                    redis_key,
                    str(now_ms),
                    str(window_ms),
                    str(limit),
                    member,
                )
            allowed = int(raw_res[0]) == 1
            remaining = max(0, int(raw_res[1]))
            reset_sec = max(1, int(raw_res[2]))
            return RateLimitDecision(
                allowed=allowed,
                limit=limit,
                remaining=remaining,
                reset_seconds=reset_sec,
                retry_after_seconds=0 if allowed else reset_sec,
            )
        except (RedisError, OSError, ValueError, TypeError) as exc:
            logger.warning(
                "Rate limiter Redis backend error on bucket=%s (%s); fail_closed=%s",
                bucket,
                type(exc).__name__,
                fail_closed,
            )
            if fail_closed:
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    reset_seconds=window_seconds,
                    retry_after_seconds=window_seconds,
                    degraded=True,
                    backend_unavailable=True,
                )
            if settings.rate_limit_in_memory_fallback:
                return self._check_in_memory(
                    redis_key=redis_key,
                    limit=limit,
                    window_seconds=window_seconds,
                    degraded=True,
                )
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=limit,
                reset_seconds=window_seconds,
                retry_after_seconds=0,
                degraded=True,
            )


_rate_limit_service = RateLimitService()


def get_rate_limit_service() -> RateLimitService:
    """Return singleton RateLimitService instance."""
    return _rate_limit_service

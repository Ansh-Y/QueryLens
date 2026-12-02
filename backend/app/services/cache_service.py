"""Two-tier workspace-isolated cache service (in-memory O(1) LRUCache + Redis L2)."""

import hashlib
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Lock
from typing import Any

from analyzer.algorithms import LRUCache
from redis import Redis as SyncRedis
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.redis_client import get_pooled_async_redis

logger = logging.getLogger(__name__)

TTL_FINGERPRINT_VALIDATE_S = 600
TTL_RECOMMENDATIONS_S = 300
TTL_EXECUTION_PLAN_S = 300
TTL_QUERY_HISTORY_S = 30
TTL_BENCHMARK_LIST_S = 60
_L1_MAX_ITEMS = 256
_L1_DEGRADED_TTL_S = 10


def make_cache_key(workspace_id: uuid.UUID, namespace: str, item_key: str) -> str:
    """Build a strictly workspace-prefixed cache key that prevents cross-tenant leakage."""
    ws_str = str(workspace_id).strip()
    ns = namespace.strip().lower()
    key = item_key.strip()
    if not ws_str or not ns or not key:
        raise ValueError("workspace_id, namespace, and item_key must be non-empty.")
    return f"ql:v1:ws:{ws_str}:{ns}:{key}"


def hash_cache_params(payload: dict[str, Any]) -> str:
    """Create a stable SHA-256 suffix for structured filter/pagination parameters."""
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


class CacheService:
    """Manages L1 LRU cache, Redis L2 distributed cache, TTLs, metrics, and invalidation."""

    def __init__(self, l1_capacity: int = _L1_MAX_ITEMS) -> None:
        self._l1: LRUCache[str, tuple[float, dict[str, Any]]] = LRUCache(capacity=l1_capacity)
        self._lock = Lock()
        self._metrics: dict[str, int] = {
            "l1_hits": 0,
            "l1_misses": 0,
            "redis_hits": 0,
            "redis_misses": 0,
            "sets": 0,
            "invalidations": 0,
            "redis_errors": 0,
        }

    def get_metrics(self) -> dict[str, Any]:
        """Return thread-safe cache hit/miss, error, and capacity telemetry."""
        with self._lock:
            total_l1 = self._metrics["l1_hits"] + self._metrics["l1_misses"]
            total_redis = self._metrics["redis_hits"] + self._metrics["redis_misses"]
            combined_hits = self._metrics["l1_hits"] + self._metrics["redis_hits"]
            combined_lookups = self._metrics["l1_hits"] + self._metrics["l1_misses"]
            return {
                **self._metrics,
                "l1_size": len(self._l1),
                "l1_capacity": self._l1.capacity,
                "l1_hit_rate": round(self._metrics["l1_hits"] / total_l1, 4) if total_l1 else 0.0,
                "redis_hit_rate": (
                    round(self._metrics["redis_hits"] / total_redis, 4) if total_redis else 0.0
                ),
                "overall_hit_rate": (
                    round(combined_hits / combined_lookups, 4) if combined_lookups else 0.0
                ),
            }

    @asynccontextmanager
    async def _redis_client(self, settings: Settings) -> AsyncIterator[Redis]:
        yield get_pooled_async_redis(settings)

    def _l1_get(self, full_key: str) -> dict[str, Any] | None:
        now = time.monotonic()
        with self._lock:
            entry = self._l1.get(full_key)
            if entry is None:
                self._metrics["l1_misses"] += 1
                return None
            expires_at, payload = entry
            if now >= expires_at:
                self._l1.delete(full_key)
                self._metrics["l1_misses"] += 1
                return None
            self._metrics["l1_hits"] += 1
            return payload

    def _l1_put(self, full_key: str, payload: dict[str, Any], ttl_seconds: int) -> None:
        expires_at = time.monotonic() + max(1, ttl_seconds)
        with self._lock:
            self._l1.put(full_key, (expires_at, payload))

    async def get_namespace_generation(
        self,
        settings: Settings,
        workspace_id: uuid.UUID,
        namespace: str,
    ) -> str:
        """Fetch monotonic workspace namespace version from Redis for O(1) list invalidation."""
        if not settings.uses_redis:
            return "local"
        gen_key = make_cache_key(workspace_id, "gen", namespace)
        try:
            async with self._redis_client(settings) as client:
                val = await client.get(gen_key)
                return str(val) if val is not None else "0"
        except (RedisError, OSError, TimeoutError, ValueError) as exc:
            with self._lock:
                self._metrics["redis_errors"] += 1
            logger.debug("Redis unavailable getting generation token (%s)", type(exc).__name__)
            return "offline"

    async def get_json(
        self,
        settings: Settings,
        *,
        workspace_id: uuid.UUID,
        namespace: str,
        item_key: str,
    ) -> dict[str, Any] | None:
        """Read JSON dictionary from L1 LRU cache, falling back to L2 Redis."""
        full_key = make_cache_key(workspace_id, namespace, item_key)
        l1_val = self._l1_get(full_key)
        if l1_val is not None:
            return l1_val
        if not settings.uses_redis:
            return None

        try:
            async with self._redis_client(settings) as client:
                raw = await client.get(full_key)
            if raw is None:
                with self._lock:
                    self._metrics["redis_misses"] += 1
                return None
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                with self._lock:
                    self._metrics["redis_misses"] += 1
                return None
            # Defense-in-depth workspace boundary check when payload embeds workspace_id.
            embedded_ws = parsed.get("workspace_id")
            if embedded_ws is not None and str(embedded_ws) != str(workspace_id):
                logger.warning("Blocked mismatched cached workspace payload on %s", full_key)
                return None
            with self._lock:
                self._metrics["redis_hits"] += 1
            self._l1_put(full_key, parsed, ttl_seconds=min(60, TTL_RECOMMENDATIONS_S))
            return parsed
        except (RedisError, OSError, TimeoutError, ValueError) as exc:
            with self._lock:
                self._metrics["redis_errors"] += 1
            logger.debug("Redis cache read failed cleanly (%s)", type(exc).__name__)
            return None

    async def set_json(
        self,
        settings: Settings,
        *,
        workspace_id: uuid.UUID,
        namespace: str,
        item_key: str,
        payload: dict[str, Any],
        ttl_seconds: int,
    ) -> None:
        """Store JSON dictionary into both L1 LRU cache and L2 Redis with explicit TTL."""
        full_key = make_cache_key(workspace_id, namespace, item_key)
        # Keep L1 TTL bounded when Redis is offline so updates propagate promptly.
        self._l1_put(full_key, payload, ttl_seconds=min(ttl_seconds, 60))
        with self._lock:
            self._metrics["sets"] += 1

        serialized = json.dumps(payload, default=str)
        if not settings.uses_redis:
            return
        try:
            async with self._redis_client(settings) as client:
                await client.setex(full_key, max(1, ttl_seconds), serialized)
        except (RedisError, OSError, TimeoutError, ValueError) as exc:
            with self._lock:
                self._metrics["redis_errors"] += 1
                self._l1.put(
                    full_key,
                    (time.monotonic() + _L1_DEGRADED_TTL_S, payload),
                )
            logger.debug("Redis cache write degraded to L1 only (%s)", type(exc).__name__)

    async def invalidate_keys(
        self,
        settings: Settings,
        *,
        workspace_id: uuid.UUID,
        targets: list[tuple[str, str]],
        bump_namespaces: list[str] | None = None,
    ) -> None:
        """Delete explicit keys from L1+Redis and increment generation tokens for namespaces."""
        full_keys = [make_cache_key(workspace_id, ns, item) for ns, item in targets]
        with self._lock:
            for fk in full_keys:
                self._l1.delete(fk)
            if bump_namespaces:
                # Purge any L1 cached list pages for the invalidated workspace/namespace.
                ws_prefix = f"ql:v1:ws:{workspace_id}:"
                for ns in bump_namespaces:
                    ns_prefix = f"{ws_prefix}{ns.strip().lower()}:"
                    for candidate in self._l1.keys_mru_to_lru():
                        if candidate.startswith(ns_prefix):
                            self._l1.delete(candidate)
            self._metrics["invalidations"] += len(full_keys) + len(bump_namespaces or [])

        if not settings.uses_redis:
            return
        try:
            async with self._redis_client(settings) as client:
                if full_keys:
                    await client.delete(*full_keys)
                for ns in bump_namespaces or []:
                    gen_key = make_cache_key(workspace_id, "gen", ns)
                    await client.incr(gen_key)
        except (RedisError, OSError, TimeoutError, ValueError) as exc:
            with self._lock:
                self._metrics["redis_errors"] += 1
            logger.debug("Redis cache invalidation degraded cleanly (%s)", type(exc).__name__)

    def invalidate_query_run_sync(
        self,
        redis_url: str,
        *,
        workspace_id: uuid.UUID,
        query_run_id: uuid.UUID,
        uses_redis: bool = True,
    ) -> None:
        """Synchronous cache invalidation invoked by Celery workers upon task completion/failure."""
        targets = [
            make_cache_key(workspace_id, "plan", str(query_run_id)),
            make_cache_key(workspace_id, "recs", str(query_run_id)),
        ]
        with self._lock:
            for fk in targets:
                self._l1.delete(fk)
            ws_prefix = f"ql:v1:ws:{workspace_id}:"
            for candidate in self._l1.keys_mru_to_lru():
                if candidate.startswith(f"{ws_prefix}history:") or candidate.startswith(
                    f"{ws_prefix}benchmarks:"
                ):
                    self._l1.delete(candidate)
            self._metrics["invalidations"] += len(targets) + 2

        if not uses_redis or not redis_url.strip():
            return

        try:
            with SyncRedis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            ) as client:
                client.delete(*targets)
                client.incr(make_cache_key(workspace_id, "gen", "history"))
                client.incr(make_cache_key(workspace_id, "gen", "benchmarks"))
        except (RedisError, OSError, TimeoutError, ValueError) as exc:
            with self._lock:
                self._metrics["redis_errors"] += 1
            logger.debug("Sync Redis invalidation skipped (%s)", type(exc).__name__)


_CACHE_SERVICE = CacheService()


def get_cache_service() -> CacheService:
    """Return process-wide singleton CacheService."""
    return _CACHE_SERVICE

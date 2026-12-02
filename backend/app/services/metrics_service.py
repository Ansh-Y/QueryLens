"""In-process HTTP, database pool, cache, and Celery worker observability metrics."""

import contextlib
import logging
import math
from collections import defaultdict, deque
from functools import lru_cache
from threading import Lock
from typing import Any

from redis import Redis as SyncRedis
from redis.asyncio import Redis as AsyncRedis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.database import async_app_engine, async_demo_engine
from app.services.cache_service import get_cache_service

logger = logging.getLogger(__name__)

_LATENCY_BUCKETS_MS = (5.0, 10.0, 25.0, 50.0, 100.0, 250.0, 500.0, 1000.0, 5000.0)
_WORKER_METRICS_KEY = "ql:v1:metrics:worker"


class MetricsRegistry:
    """Thread-safe low-cardinality telemetry registry (stores zero SQL text or PII)."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.reset()

    def reset(self) -> None:
        """Reset all in-memory HTTP and fallback worker counters (used in tests)."""
        with self._lock:
            self._total_requests = 0
            self._errors_4xx = 0
            self._errors_5xx = 0
            self._duration_ms_sum = 0.0
            self._duration_samples_ms: deque[float] = deque(maxlen=1000)
            self._bucket_counts: dict[float, int] = dict.fromkeys(_LATENCY_BUCKETS_MS, 0)
            self._route_counts: dict[tuple[str, str, str], int] = defaultdict(int)
            self._fallback_worker = {
                "completed": 0,
                "failed": 0,
                "timed_out": 0,
                "total_duration_ms": 0,
            }

    def record_http_request(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_ms: float,
    ) -> None:
        """Record one completed HTTP request with bounded route cardinality."""
        clean_duration = max(0.0, float(duration_ms))
        status_class = f"{status_code // 100}xx"
        safe_route = route if route.startswith("/") and len(route) <= 80 else "/unmatched"

        with self._lock:
            self._total_requests += 1
            if 400 <= status_code < 500:
                self._errors_4xx += 1
            elif status_code >= 500:
                self._errors_5xx += 1

            self._duration_ms_sum += clean_duration
            self._duration_samples_ms.append(clean_duration)
            for bound in _LATENCY_BUCKETS_MS:
                if clean_duration <= bound:
                    self._bucket_counts[bound] += 1
            self._route_counts[(method.upper(), safe_route, status_class)] += 1

    def record_worker_task_sync(
        self,
        redis_url: str,
        *,
        status: str,
        duration_ms: float,
    ) -> None:
        """Increment aggregate Celery task counters locally and in Redis (fail-soft)."""
        clean_status = status if status in {"completed", "failed", "timed_out"} else "failed"
        int_duration = max(0, int(round(duration_ms)))

        with self._lock:
            self._fallback_worker[clean_status] = self._fallback_worker.get(clean_status, 0) + 1
            self._fallback_worker["total_duration_ms"] += int_duration

        client: SyncRedis | None = None
        try:
            client = SyncRedis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=0.5,
                socket_timeout=0.5,
            )
            pipe = client.pipeline(transaction=False)
            pipe.hincrby(_WORKER_METRICS_KEY, clean_status, 1)
            pipe.hincrby(_WORKER_METRICS_KEY, "total_duration_ms", int_duration)
            pipe.execute()
        except (RedisError, OSError):
            logger.debug("Worker metric Redis update skipped due to transient connection issue.")
        finally:
            if client is not None:
                with contextlib.suppress(Exception):
                    client.close()

    async def _read_worker_metrics(self, settings: Settings) -> dict[str, int | float]:
        client: AsyncRedis | None = None
        raw: dict[Any, Any] = {}
        try:
            client = AsyncRedis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=0.5,
                socket_timeout=0.5,
            )
            raw = await client.hgetall(_WORKER_METRICS_KEY)
        except (RedisError, OSError):
            raw = {}
        finally:
            if client is not None:
                with contextlib.suppress(Exception):
                    await client.aclose()

        with self._lock:
            fallback = dict(self._fallback_worker)

        completed = int(raw.get("completed", fallback["completed"]))
        failed = int(raw.get("failed", fallback["failed"]))
        timed_out = int(raw.get("timed_out", fallback["timed_out"]))
        total_dur_ms = int(raw.get("total_duration_ms", fallback["total_duration_ms"]))
        total_jobs = completed + failed + timed_out
        avg_ms = round(total_dur_ms / total_jobs, 2) if total_jobs > 0 else 0.0
        failure_rate = round((failed + timed_out) / total_jobs, 4) if total_jobs > 0 else 0.0
        return {
            "total_jobs": total_jobs,
            "completed": completed,
            "failed": failed,
            "timed_out": timed_out,
            "failure_rate": failure_rate,
            "avg_duration_ms": avg_ms,
        }

    @staticmethod
    def _pool_stats(pool: Any) -> dict[str, int]:
        stats: dict[str, int] = {
            "pool_size": 0,
            "checked_in": 0,
            "checked_out": 0,
            "overflow": 0,
        }
        for key, fn_name in (
            ("pool_size", "size"),
            ("checked_in", "checkedin"),
            ("checked_out", "checkedout"),
            ("overflow", "overflow"),
        ):
            fn = getattr(pool, fn_name, None)
            if callable(fn):
                with contextlib.suppress(Exception):
                    stats[key] = int(fn())
        return stats

    async def snapshot(self, settings: Settings) -> dict[str, Any]:
        """Build a complete JSON observability snapshot with zero PII or SQL leakage."""
        with self._lock:
            samples = sorted(self._duration_samples_ms)
            total = self._total_requests
            avg_ms = round(self._duration_ms_sum / total, 2) if total > 0 else 0.0
            p50_ms = round(_percentile(samples, 0.50), 2)
            p95_ms = round(_percentile(samples, 0.95), 2)
            err_4xx = self._errors_4xx
            err_5xx = self._errors_5xx
            error_rate = round((err_4xx + err_5xx) / total, 4) if total > 0 else 0.0
            buckets = dict(self._bucket_counts)
            route_counts = {
                f"{method} {route} [{status_cls}]": count
                for (method, route, status_cls), count in sorted(self._route_counts.items())
            }
            duration_sum = round(self._duration_ms_sum, 3)

        worker_metrics = await self._read_worker_metrics(settings)
        cache_metrics = get_cache_service().get_metrics()

        return {
            "http": {
                "total_requests": total,
                "errors_4xx": err_4xx,
                "errors_5xx": err_5xx,
                "error_rate": error_rate,
                "avg_latency_ms": avg_ms,
                "p50_latency_ms": p50_ms,
                "p95_latency_ms": p95_ms,
                "duration_ms_sum": duration_sum,
                "latency_buckets_ms": buckets,
                "routes": route_counts,
            },
            "database_pools": {
                "app_db": self._pool_stats(async_app_engine.pool),
                "demo_db": self._pool_stats(async_demo_engine.pool),
            },
            "cache": cache_metrics,
            "celery_worker": worker_metrics,
        }

    async def render_prometheus(self, settings: Settings) -> str:
        """Render safe Prometheus text exposition output for scraping."""
        snap = await self.snapshot(settings)
        http = snap["http"]
        app_pool = snap["database_pools"]["app_db"]
        demo_pool = snap["database_pools"]["demo_db"]
        cache = snap["cache"]
        worker = snap["celery_worker"]

        lines: list[str] = [
            "# HELP querylens_http_requests_total Total HTTP requests handled by status class.",
            "# TYPE querylens_http_requests_total counter",
            f'querylens_http_requests_total{{status_class="all"}} {http["total_requests"]}',
            f'querylens_http_requests_total{{status_class="4xx"}} {http["errors_4xx"]}',
            f'querylens_http_requests_total{{status_class="5xx"}} {http["errors_5xx"]}',
            "# HELP querylens_http_request_duration_ms Request duration histogram in milliseconds.",
            "# TYPE querylens_http_request_duration_ms histogram",
        ]
        for bound, count in http["latency_buckets_ms"].items():
            lines.append(f'querylens_http_request_duration_ms_bucket{{le="{bound}"}} {count}')
        lines.extend(
            [
                f'querylens_http_request_duration_ms_bucket{{le="+Inf"}} {http["total_requests"]}',
                f"querylens_http_request_duration_ms_sum {http['duration_ms_sum']}",
                f"querylens_http_request_duration_ms_count {http['total_requests']}",
                "# HELP querylens_db_pool_connections PostgreSQL connection pool gauges.",
                "# TYPE querylens_db_pool_connections gauge",
                (f'querylens_db_pool_connections{{db="app",state="size"}} {app_pool["pool_size"]}'),
                (
                    'querylens_db_pool_connections{db="app",state="checked_out"} '
                    f"{app_pool['checked_out']}"
                ),
                (
                    'querylens_db_pool_connections{db="app",state="checked_in"} '
                    f"{app_pool['checked_in']}"
                ),
                (
                    f'querylens_db_pool_connections{{db="demo",state="size"}} '
                    f"{demo_pool['pool_size']}"
                ),
                (
                    'querylens_db_pool_connections{db="demo",state="checked_out"} '
                    f"{demo_pool['checked_out']}"
                ),
                "# HELP querylens_cache_events_total Cache hit, miss, and error totals.",
                "# TYPE querylens_cache_events_total counter",
                f'querylens_cache_events_total{{event="l1_hit"}} {cache.get("l1_hits", 0)}',
                f'querylens_cache_events_total{{event="redis_hit"}} {cache.get("redis_hits", 0)}',
                f'querylens_cache_events_total{{event="miss"}} {cache.get("misses", 0)}',
                (
                    'querylens_cache_events_total{event="invalidation"} '
                    f"{cache.get('invalidations', 0)}"
                ),
                (
                    'querylens_cache_events_total{event="redis_error"} '
                    f"{cache.get('redis_errors', 0)}"
                ),
                "# HELP querylens_celery_jobs_total Celery analysis task outcomes.",
                "# TYPE querylens_celery_jobs_total counter",
                f'querylens_celery_jobs_total{{status="completed"}} {worker["completed"]}',
                f'querylens_celery_jobs_total{{status="failed"}} {worker["failed"]}',
                f'querylens_celery_jobs_total{{status="timed_out"}} {worker["timed_out"]}',
            ]
        )
        return "\n".join(lines) + "\n"


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    idx = min(len(sorted_values) - 1, max(0, math.ceil(pct * len(sorted_values)) - 1))
    return sorted_values[idx]


@lru_cache
def get_metrics_registry() -> MetricsRegistry:
    """Return singleton observability metrics registry."""
    return MetricsRegistry()

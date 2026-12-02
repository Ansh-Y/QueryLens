"""Sliding Window Latency Anomaly Detector isolated per (workspace_id, sql_fingerprint).

Statistical Method (Rolling Window Z-Score + Robust Modified Z-Score):
    For a configured time window W (default 3600s) and fingerprint key (workspace_id, fp):
    1. Evict expired samples older than (current_ts - W) from the front of the time-ordered deque
       in O(1) amortized time per sample.
    2. Require at least `min_samples` prior in-window baseline samples (default 5) before flagging
       anomalies; otherwise emit status="insufficient_samples" so cold starts do not false-alarm.
    3. Compute over baseline samples B:
       - Mean mu and sample standard deviation s (ddof=1) -> z = (x - mu) / s
       - Median m and Median Absolute Deviation MAD = median(|b_i - m|)
         -> Modified Z-score (Iglewicz-Hoaglin): M = 0.6745 * (x - m) / MAD
       - Relative fold change r = x / max(m, mu, 1e-6)
    4. Classify observation x as a latency spike iff:
       (z >= z_score_threshold OR M >= mad_threshold OR (zero_variance and r >= min_relative_ratio))
       AND r >= min_relative_ratio
       AND (x - baseline_center) >= min_absolute_delta_ms
       Requiring both statistical deviation and minimum practical ratio/delta avoids false positives
       on near-constant sub-millisecond jitter.

Time Complexity:
    - observe(): O(N_w) where N_w is the count of active samples inside the window for that
      fingerprint (O(1) amortized eviction + O(N_w) statistical summary; bounded by window/max_samples).
"""

import math
from collections import deque
from dataclasses import dataclass
from statistics import median
from typing import Literal

AnomalyStatus = Literal["normal", "spike", "insufficient_samples", "stale_ignored"]


@dataclass(frozen=True)
class LatencySample:
    """Single timestamped latency measurement belonging to a workspace fingerprint."""

    timestamp_epoch_s: float
    latency_ms: float
    run_id: str | None = None


@dataclass(frozen=True)
class LatencyAnomalyResult:
    """Statistical evaluation output returned when observing a query latency measurement."""

    workspace_id: str
    sql_fingerprint: str
    status: AnomalyStatus
    is_spike: bool
    observed_latency_ms: float
    window_sample_count: int
    baseline_mean_ms: float | None = None
    baseline_median_ms: float | None = None
    baseline_stddev_ms: float | None = None
    z_score: float | None = None
    modified_z_score: float | None = None
    relative_ratio: float | None = None
    reason: str = ""


class SlidingWindowLatencyDetector:
    """Detects latency spikes over a sliding time window partitioned by workspace and fingerprint."""

    def __init__(
        self,
        *,
        window_seconds: float = 3600.0,
        min_samples: int = 5,
        z_score_threshold: float = 2.5,
        mad_threshold: float = 3.5,
        min_relative_ratio: float = 2.0,
        min_absolute_delta_ms: float = 5.0,
        max_samples_per_key: int = 1000,
    ) -> None:
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive.")
        if min_samples < 2:
            raise ValueError("min_samples must be at least 2.")
        if max_samples_per_key < min_samples:
            raise ValueError("max_samples_per_key must be >= min_samples.")
        self._window_seconds = window_seconds
        self._min_samples = min_samples
        self._z_score_threshold = z_score_threshold
        self._mad_threshold = mad_threshold
        self._min_relative_ratio = min_relative_ratio
        self._min_absolute_delta_ms = min_absolute_delta_ms
        self._max_samples_per_key = max_samples_per_key
        self._windows: dict[tuple[str, str], deque[LatencySample]] = {}
        self._latest_ts: dict[tuple[str, str], float] = {}

    def _evict_expired(
        self,
        key: tuple[str, str],
        window: deque[LatencySample],
        reference_ts: float,
    ) -> None:
        cutoff = reference_ts - self._window_seconds
        while window and window[0].timestamp_epoch_s < cutoff:
            window.popleft()
        while len(window) > self._max_samples_per_key:
            window.popleft()
        if not window:
            self._latest_ts.pop(key, None)

    def observe(
        self,
        workspace_id: str,
        sql_fingerprint: str,
        latency_ms: float,
        *,
        timestamp_epoch_s: float,
        run_id: str | None = None,
    ) -> LatencyAnomalyResult:
        """Record one latency observation and return anomaly classification against baseline."""
        if latency_ms < 0:
            raise ValueError("latency_ms cannot be negative.")
        ws = workspace_id.strip()
        fp = sql_fingerprint.strip()
        if not ws or not fp:
            raise ValueError("workspace_id and sql_fingerprint must be non-empty.")

        key = (ws, fp)
        window = self._windows.setdefault(key, deque())
        latest_ts = max(self._latest_ts.get(key, timestamp_epoch_s), timestamp_epoch_s)
        self._latest_ts[key] = latest_ts

        # Evict samples falling outside the active trailing window.
        self._evict_expired(key, window, latest_ts)

        # Ignore sample if it already expired before arrival relative to latest stream clock.
        if timestamp_epoch_s < latest_ts - self._window_seconds:
            return LatencyAnomalyResult(
                workspace_id=ws,
                sql_fingerprint=fp,
                status="stale_ignored",
                is_spike=False,
                observed_latency_ms=latency_ms,
                window_sample_count=len(window),
                reason="Sample timestamp already falls outside the active sliding window.",
            )

        baseline_values = [sample.latency_ms for sample in window]
        n = len(baseline_values)

        if n < self._min_samples:
            window.append(LatencySample(timestamp_epoch_s, latency_ms, run_id))
            return LatencyAnomalyResult(
                workspace_id=ws,
                sql_fingerprint=fp,
                status="insufficient_samples",
                is_spike=False,
                observed_latency_ms=latency_ms,
                window_sample_count=len(window),
                reason=(
                    f"Collected {n} baseline sample(s) in window; minimum {self._min_samples} "
                    "required before spike detection."
                ),
            )

        mean_val = sum(baseline_values) / n
        variance = sum((x - mean_val) ** 2 for x in baseline_values) / (n - 1)
        stddev_val = math.sqrt(variance)
        median_val = float(median(baseline_values))
        mad_val = float(median([abs(x - median_val) for x in baseline_values]))

        z_score = (latency_ms - mean_val) / stddev_val if stddev_val > 1e-9 else None
        mod_z = (
            (0.6745 * (latency_ms - median_val) / mad_val) if mad_val > 1e-9 else None
        )
        baseline_center = median_val if median_val > 0 else mean_val
        ratio = latency_ms / max(baseline_center, 1e-6)
        delta_ms = latency_ms - baseline_center

        stat_trigger = (
            (z_score is not None and z_score >= self._z_score_threshold)
            or (mod_z is not None and mod_z >= self._mad_threshold)
            or (stddev_val <= 1e-9 and ratio >= self._min_relative_ratio)
        )
        practical_trigger = (
            ratio >= self._min_relative_ratio
            and delta_ms >= self._min_absolute_delta_ms
        )
        is_spike = bool(stat_trigger and practical_trigger)

        # Append after baseline evaluation (or avoid polluting baseline excessively, wait:
        # standard telemetry tracks all observed samples chronologically inside the window).
        window.append(LatencySample(timestamp_epoch_s, latency_ms, run_id))
        while len(window) > self._max_samples_per_key:
            window.popleft()

        status: AnomalyStatus = "spike" if is_spike else "normal"
        reason = (
            f"Observed {latency_ms:.2f} ms vs baseline median {median_val:.2f} ms "
            f"({ratio:.2f}x, delta {delta_ms:+.2f} ms)."
            if is_spike
            else f"Within baseline tolerance (median {median_val:.2f} ms, mean {mean_val:.2f} ms)."
        )

        return LatencyAnomalyResult(
            workspace_id=ws,
            sql_fingerprint=fp,
            status=status,
            is_spike=is_spike,
            observed_latency_ms=round(latency_ms, 3),
            window_sample_count=len(window),
            baseline_mean_ms=round(mean_val, 3),
            baseline_median_ms=round(median_val, 3),
            baseline_stddev_ms=round(stddev_val, 3),
            z_score=round(z_score, 3) if z_score is not None else None,
            modified_z_score=round(mod_z, 3) if mod_z is not None else None,
            relative_ratio=round(ratio, 3),
            reason=reason,
        )

    def window_size(self, workspace_id: str, sql_fingerprint: str) -> int:
        """Return active sample count in the window for a workspace/fingerprint."""
        return len(
            self._windows.get((workspace_id.strip(), sql_fingerprint.strip()), ())
        )

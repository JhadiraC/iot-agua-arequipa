"""In-memory HTTP observability metrics tracker for GET /api/v1/cloud-metrics."""

from __future__ import annotations

import statistics
import threading
import time
from collections import defaultdict, deque

from app.schemas import CloudMetricsResponse, EndpointMetric


class CloudMetricsTracker:
    """Thread-safe runtime metrics collector (latency avg/p50/p95, errors, availability)."""

    def __init__(self, max_samples: int = 5000) -> None:
        self._lock = threading.Lock()
        self._started_at = time.monotonic()
        self._latencies_ms: deque[float] = deque(maxlen=max_samples)
        self._total_requests = 0
        self._successful_requests = 0
        self._client_errors_4xx = 0
        self._server_errors_5xx = 0
        self._by_endpoint: dict[str, dict[str, float]] = defaultdict(
            lambda: {"requests": 0.0, "errors": 0.0, "sum_latency_ms": 0.0}
        )

    def reset(self) -> None:
        with self._lock:
            self._started_at = time.monotonic()
            self._latencies_ms.clear()
            self._total_requests = 0
            self._successful_requests = 0
            self._client_errors_4xx = 0
            self._server_errors_5xx = 0
            self._by_endpoint.clear()

    def record(self, method: str, path: str, status_code: int, latency_ms: float) -> None:
        endpoint_key = f"{method.upper()} {path}"
        with self._lock:
            self._total_requests += 1
            self._latencies_ms.append(latency_ms)

            if status_code >= 500:
                self._server_errors_5xx += 1
            elif status_code >= 400:
                self._client_errors_4xx += 1
            else:
                self._successful_requests += 1

            bucket = self._by_endpoint[endpoint_key]
            bucket["requests"] += 1.0
            bucket["sum_latency_ms"] += latency_ms
            if status_code >= 400:
                bucket["errors"] += 1.0

    def snapshot(self, storage_mode: str) -> CloudMetricsResponse:
        with self._lock:
            total = self._total_requests
            uptime = round(time.monotonic() - self._started_at, 2)
            latencies = list(self._latencies_ms)
            ok = self._successful_requests
            c4xx = self._client_errors_4xx
            s5xx = self._server_errors_5xx
            endpoints_raw = {k: dict(v) for k, v in self._by_endpoint.items()}

        if latencies:
            sorted_lat = sorted(latencies)
            avg_lat = round(statistics.mean(sorted_lat), 2)
            p50_lat = round(statistics.median(sorted_lat), 2)
            p95_idx = max(0, min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95) - 1))
            p95_lat = round(sorted_lat[p95_idx], 2)
            max_lat = round(sorted_lat[-1], 2)
        else:
            avg_lat = p50_lat = p95_lat = max_lat = 0.0

        # Cloud SRE availability: percentage of requests that did not fail with 5xx
        availability = (
            round(((total - s5xx) / total) * 100.0, 2) if total > 0 else 100.0
        )

        by_endpoint = [
            EndpointMetric(
                endpoint=ep,
                requests=int(stats["requests"]),
                errors=int(stats["errors"]),
                avg_latency_ms=round(stats["sum_latency_ms"] / stats["requests"], 2)
                if stats["requests"]
                else 0.0,
            )
            for ep, stats in sorted(endpoints_raw.items())
        ]

        return CloudMetricsResponse(
            storage_mode=storage_mode,
            uptime_seconds=uptime,
            total_requests=total,
            successful_requests=ok,
            client_errors_4xx=c4xx,
            server_errors_5xx=s5xx,
            availability_percentage=availability,
            avg_latency_ms=avg_lat,
            p50_latency_ms=p50_lat,
            p95_latency_ms=p95_lat,
            max_latency_ms=max_lat,
            by_endpoint=by_endpoint,
        )

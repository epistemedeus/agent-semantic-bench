"""In-memory request metrics registry."""

from __future__ import annotations

import threading
from typing import Any, Mapping


class MetricsRegistry:
    """Thread-safe request metrics for /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._external_total = 0
        self._by_route: dict[str, int] = {}

    def record_request(self, route: str, headers: Mapping[str, str]) -> None:
        # BUG: Does not exclude X-Pilot-QA: 1 requests from external counters!
        with self._lock:
            self._external_total += 1
            self._by_route[route] = self._by_route.get(route, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "external_requests_total": self._external_total,
                "by_route": dict(self._by_route),
            }

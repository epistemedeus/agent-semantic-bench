"""External request metrics store for /api/metrics."""

from __future__ import annotations

import threading
from typing import Any


class MetricsStore:
    """Tracks external HTTP traffic metrics.

    BUGGY STARTER: counts X-Pilot-QA: 1 requests in external totals.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._external_requests = 0
        self._challenges_402 = 0
        self._settled_200 = 0
        self._routes: dict[str, int] = {}

    def record(self, route: str, status_code: int, headers: dict[str, str]) -> None:
        # BUG: does not exclude X-Pilot-QA: 1 requests
        with self._lock:
            self._external_requests += 1
            if status_code == 402:
                self._challenges_402 += 1
            elif status_code == 200:
                self._settled_200 += 1
            self._routes[route] = self._routes.get(route, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "external_requests": self._external_requests,
                "challenges_402": self._challenges_402,
                "settled_200": self._settled_200,
                "routes": dict(self._routes),
            }

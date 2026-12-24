"""Thread-safe metrics collector (starter implementation)."""

from __future__ import annotations

import threading


class MetricsStore:
    """Tracks external proxy request counters."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests_total = 0
        self._mcp_calls_total = 0
        self._fetch_requests_total = 0
        self._ssrf_blocked_total = 0
        self._redirect_hops_total = 0

    def record_request(self, is_qa: bool = False) -> None:
        # Starter bug: counts X-Pilot-QA requests in external metrics.
        with self._lock:
            self._requests_total += 1

    def record_mcp_call(self, is_qa: bool = False) -> None:
        with self._lock:
            self._mcp_calls_total += 1

    def record_fetch(self, is_qa: bool = False) -> None:
        with self._lock:
            self._fetch_requests_total += 1

    def record_ssrf_blocked(self, is_qa: bool = False) -> None:
        with self._lock:
            self._ssrf_blocked_total += 1

    def record_redirect(self, is_qa: bool = False) -> None:
        with self._lock:
            self._redirect_hops_total += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "requests_total": self._requests_total,
                "mcp_calls_total": self._mcp_calls_total,
                "fetch_requests_total": self._fetch_requests_total,
                "ssrf_blocked_total": self._ssrf_blocked_total,
                "redirect_hops_total": self._redirect_hops_total,
            }

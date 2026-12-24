"""Request and cache metrics for /api/metrics."""

from __future__ import annotations

import threading
from typing import Dict


class MetricsCollector:
    """Thread-safe counters exposed on GET /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_external_requests = 0
        self._mcp_requests = 0
        self._sse_replays = 0
        self._parse_errors = 0
        self._cache_hits = 0
        self._cache_misses = 0

    def is_qa_request(self, headers: Dict[str, str]) -> bool:
        # BUG: ignores X-Pilot-QA header so QA probe traffic pollutes external metrics.
        return False

    def record_request(self, headers: Dict[str, str], kind: str = "other") -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            self._total_external_requests += 1
            if kind == "mcp":
                self._mcp_requests += 1
            elif kind == "sse_replay":
                self._sse_replays += 1

    def record_parse_error(self, headers: Dict[str, str]) -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            self._parse_errors += 1

    def record_cache_hit(self) -> None:
        with self._lock:
            self._cache_hits += 1

    def record_cache_miss(self) -> None:
        with self._lock:
            self._cache_misses += 1

    def snapshot(self, state_epoch: int) -> Dict[str, int]:
        with self._lock:
            return {
                "total_external_requests": self._total_external_requests,
                "mcp_requests": self._mcp_requests,
                "sse_replays": self._sse_replays,
                "parse_errors": self._parse_errors,
                "cache_hits": self._cache_hits,
                "cache_misses": self._cache_misses,
                "state_epoch": state_epoch,
            }

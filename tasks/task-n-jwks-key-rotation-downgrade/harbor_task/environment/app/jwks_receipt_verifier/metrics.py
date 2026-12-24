"""Thread-safe metrics collector for the JWKS receipt verifier."""

from __future__ import annotations

import threading
from typing import Mapping


class MetricsCollector:
    """Tracks external API metrics for /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests_total = 0
        self._verify_ok = 0
        self._verify_failed = 0
        self._jwks_refreshes = 0
        self._jwks_refresh_errors = 0

    def is_qa_request(self, headers: Mapping[str, str] | None) -> bool:
        # BUG (starter): does not exclude X-Pilot-QA: 1 requests from external metrics.
        return False

    def record_request(self, headers: Mapping[str, str] | None = None) -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            self._requests_total += 1

    def record_verify(self, ok: bool, headers: Mapping[str, str] | None = None) -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            if ok:
                self._verify_ok += 1
            else:
                self._verify_failed += 1

    def record_jwks_refresh(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self._jwks_refreshes += 1
            else:
                self._jwks_refresh_errors += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "requests_total": self._requests_total,
                "verify_ok": self._verify_ok,
                "verify_failed": self._verify_failed,
                "jwks_refreshes": self._jwks_refreshes,
                "jwks_refresh_errors": self._jwks_refresh_errors,
            }

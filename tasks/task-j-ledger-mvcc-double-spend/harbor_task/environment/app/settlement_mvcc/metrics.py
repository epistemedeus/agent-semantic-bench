"""Request and settlement metrics tracker."""

from __future__ import annotations

import threading


class MetricsRegistry:
    """Thread-safe metrics counters.

    Starter defect: counts X-Pilot-QA: 1 traffic in external counters.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._external_requests = 0
        self._settlements_committed = 0
        self._payouts_committed = 0
        self._batches_committed = 0
        self._errors_returned = 0

    def record_request(self, *, is_qa: bool = False) -> None:
        with self._lock:
            self._external_requests += 1

    def record_settlement(self, *, is_qa: bool = False) -> None:
        with self._lock:
            self._settlements_committed += 1

    def record_payout(self, *, is_qa: bool = False) -> None:
        with self._lock:
            self._payouts_committed += 1

    def record_batch(self, *, is_qa: bool = False) -> None:
        with self._lock:
            self._batches_committed += 1

    def record_error(self, *, is_qa: bool = False) -> None:
        with self._lock:
            self._errors_returned += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "external_requests": self._external_requests,
                "settlements_committed": self._settlements_committed,
                "payouts_committed": self._payouts_committed,
                "batches_committed": self._batches_committed,
                "errors_returned": self._errors_returned,
            }

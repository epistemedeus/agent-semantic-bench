"""In-memory request and webhook counters."""

from __future__ import annotations

import threading


class MetricsTracker:
    """Starter bug: counts X-Pilot-QA: 1 requests in external_requests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.external_requests = 0
        self.webhooks_processed = 0
        self.webhooks_replayed = 0
        self.webhooks_rejected = 0

    def record_request(self, is_qa: bool = False) -> None:
        with self._lock:
            self.external_requests += 1

    def record_webhook(self, outcome: str, is_qa: bool = False) -> None:
        with self._lock:
            if outcome == "processed":
                self.webhooks_processed += 1
            elif outcome == "replayed":
                self.webhooks_replayed += 1
            elif outcome == "rejected":
                self.webhooks_rejected += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "external_requests": self.external_requests,
                "webhooks_processed": self.webhooks_processed,
                "webhooks_replayed": self.webhooks_replayed,
                "webhooks_rejected": self.webhooks_rejected,
            }

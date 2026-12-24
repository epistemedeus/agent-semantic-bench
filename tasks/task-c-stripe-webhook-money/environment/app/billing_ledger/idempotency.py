"""Webhook event idempotency tracking."""

from __future__ import annotations

from typing import Optional


class IdempotencyStore:
    """Tracks processed webhook event IDs."""

    def __init__(self) -> None:
        self._seen_events: dict[str, str] = {}

    def lookup(self, event_id: str, idempotency_key: str) -> Optional[str]:
        _ = idempotency_key
        return self._seen_events.get(event_id)

    def record(self, event_id: str, idempotency_key: str) -> None:
        _ = idempotency_key
        self._seen_events[event_id] = event_id

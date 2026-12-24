"""SSE event log and Last-Event-ID replay buffer."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time


class InvalidLastEventIdError(Exception):
    """Raised when a Last-Event-ID header is invalid or unknown for the caller session."""


@dataclass(frozen=True)
class EventRecord:
    event_id: str
    tenant_id: str
    session_id: str
    event_type: str
    payload: str
    created_at: float


class EventLog:
    """SSE event log.

    NOTE: Starter implementation uses a single global ring buffer indexed by
    global monotonic integer IDs, ignoring tenant_id and session_id on replay.
    """

    def __init__(self, secret: str, max_per_session: int = 256) -> None:
        self._secret = secret
        self._max_events = max_per_session * 8
        self._seq = 0
        self._events: list[EventRecord] = []
        self._lock = asyncio.Lock()

    async def append(
        self,
        tenant_id: str,
        session_id: str,
        payload: str,
        event_type: str = "message",
    ) -> EventRecord:
        async with self._lock:
            self._seq += 1
            rec = EventRecord(
                event_id=str(self._seq),
                tenant_id=tenant_id,
                session_id=session_id,
                event_type=event_type,
                payload=payload,
                created_at=time.time(),
            )
            self._events.append(rec)
            if len(self._events) > self._max_events:
                self._events = self._events[-self._max_events :]
            return rec

    async def list_session_events(self, tenant_id: str, session_id: str) -> list[EventRecord]:
        async with self._lock:
            return [e for e in self._events if e.session_id == session_id]

    async def replay_after(
        self,
        tenant_id: str,
        session_id: str,
        last_event_id: str,
    ) -> list[EventRecord]:
        async with self._lock:
            try:
                cursor = int(last_event_id.strip())
            except ValueError:
                return []
            return [e for e in self._events if int(e.event_id) > cursor]

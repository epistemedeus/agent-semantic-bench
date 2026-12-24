"""Server-Sent Events (SSE) formatting, parsing, and Last-Event-ID replay."""

from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Dict, List, Optional


@dataclass(frozen=True)
class SSEEvent:
    event_id: int
    event: str
    data: str


class SSEFramingError(ValueError):
    """Raised when an SSE stream contains an incomplete or malformed frame."""


def format_sse_event(event_id: int, data: str, event_type: str = "message") -> str:
    """Format a single SSE event block.

    BUG: does not split multi-line data into separate 'data:' lines.
    """
    return f"id: {event_id}\nevent: {event_type}\ndata: {data}\n\n"


def parse_sse_stream(raw: bytes) -> List[SSEEvent]:
    """Parse SSE text into structured SSEEvent objects.

    BUG: splits naively on newline without accumulating multi-line data fields
    or detecting an unterminated trailing frame.
    """
    text = raw.decode("utf-8", errors="ignore")
    events: List[SSEEvent] = []
    current_id = 0
    current_event = "message"
    for line in text.splitlines():
        if line.startswith("id:"):
            try:
                current_id = int(line[3:].strip())
            except ValueError:
                current_id = 0
        elif line.startswith("event:"):
            current_event = line[6:].strip()
        elif line.startswith("data:"):
            events.append(SSEEvent(event_id=current_id, event=current_event, data=line[5:].lstrip()))
    return events


class EventLog:
    """In-memory event store for SSE replay.

    BUGS:
    1. Shares one global list across all sessions instead of scoping by session_id.
    2. replay_after uses >= instead of >, duplicating the Last-Event-ID event.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_id = 1
        self._events: List[SSEEvent] = []

    def append(self, session_id: str, data: str, event_type: str = "message") -> SSEEvent:
        with self._lock:
            ev = SSEEvent(event_id=self._next_id, event=event_type, data=data)
            self._next_id += 1
            self._events.append(ev)
            return ev

    def replay_after(self, session_id: str, last_event_id: Optional[int]) -> List[SSEEvent]:
        with self._lock:
            if last_event_id is None:
                return list(self._events)
            return [ev for ev in self._events if ev.event_id >= last_event_id]

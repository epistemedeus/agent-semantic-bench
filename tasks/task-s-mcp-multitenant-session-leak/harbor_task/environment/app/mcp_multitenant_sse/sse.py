"""Server-Sent Events (SSE) wire formatting utilities."""

from __future__ import annotations

from .event_log import EventRecord


def format_sse_event(event: EventRecord) -> bytes:
    """Format a single EventRecord as an RFC/WHATWG SSE frame."""
    if "\r" in event.event_id or "\n" in event.event_id:
        raise ValueError("Event ID must not contain CR or LF")
    if "\r" in event.event_type or "\n" in event.event_type:
        raise ValueError("Event type must not contain CR or LF")
    lines = [f"id: {event.event_id}", f"event: {event.event_type}"]
    for data_line in event.payload.splitlines() or [""]:
        lines.append(f"data: {data_line}")
    return ("\n".join(lines) + "\n\n").encode("utf-8")


def format_sse_stream(events: list[EventRecord]) -> bytes:
    """Format a batch of EventRecords into an SSE response body."""
    if not events:
        return b": no-events\n\n"
    return b"".join(format_sse_event(e) for e in events)

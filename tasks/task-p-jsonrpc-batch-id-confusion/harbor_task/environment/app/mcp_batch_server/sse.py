"""Streamable HTTP SSE response formatting."""

from __future__ import annotations

import json
from typing import Any


def format_sse_frames(payload: dict[str, Any] | list[dict[str, Any]]) -> bytes:
    """Serialize one or more JSON-RPC responses as SSE frames.

    BUG (starter): omits 'event: message' header and emits a raw batch array
    as a single frame without event typing.
    """
    items = payload if isinstance(payload, list) else [payload]
    chunks: list[str] = []
    for item in items:
        chunks.append(f"data: {json.dumps(item, separators=(',', ':'))}\n\n")
    return "".join(chunks).encode("utf-8")

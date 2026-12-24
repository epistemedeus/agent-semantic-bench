"""Tool result cache for MCP tools/call responses."""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional


class ToolResultCache:
    """In-memory tool result cache.

    BUGS in starter implementation:
    1. Keys entries only by tool_name, ignoring session_id, arguments, and state_epoch.
    2. Caches mutating tools as well as read-only tools.
    3. Provides get_stale_fallback() which serves stale HTTP 200 responses on errors.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._store: Dict[str, Dict[str, Any]] = {}
        self._last_result: Optional[Dict[str, Any]] = None

    def get(
        self,
        session_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        state_epoch: int,
        is_read_only: bool,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._store.get(tool_name)

    def put(
        self,
        session_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        state_epoch: int,
        is_read_only: bool,
        result: Dict[str, Any],
    ) -> None:
        with self._lock:
            self._store[tool_name] = result
            self._last_result = result

    def invalidate_session(self, session_id: str) -> None:
        # BUG: no-op invalidation leaves stale entries active after writes.
        pass

    def get_stale_fallback(self, tool_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            if tool_name and tool_name in self._store:
                return self._store[tool_name]
            return self._last_result

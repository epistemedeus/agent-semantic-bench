"""MCP session registry managing Mcp-Session-Id lifecycle."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import secrets
import time

from .auth import RequestContext


class SessionNotFoundError(Exception):
    """Raised when an Mcp-Session-Id does not exist."""


class TenantSessionMismatchError(Exception):
    """Raised when an authenticated caller attempts to use another tenant or subject session."""


@dataclass(frozen=True)
class SessionRecord:
    session_id: str
    tenant_id: str
    sub: str
    resource: str
    created_at: float


class SessionManager:
    """In-memory session store.

    NOTE: Starter implementation looks up sessions by session_id only and
    does not verify tenant_id, sub, or canonical resource ownership.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, SessionRecord] = {}
        self._lock = asyncio.Lock()

    async def create_session(self, ctx: RequestContext) -> SessionRecord:
        async with self._lock:
            session_id = f"mcp-sess-{secrets.token_urlsafe(18)}"
            record = SessionRecord(
                session_id=session_id,
                tenant_id=ctx.tenant_id,
                sub=ctx.sub,
                resource=ctx.resource,
                created_at=time.time(),
            )
            self._sessions[session_id] = record
            return record

    async def resolve_session(self, session_id: str, ctx: RequestContext) -> SessionRecord:
        async with self._lock:
            record = self._sessions.get(session_id)
            if record is None:
                raise SessionNotFoundError(f"Unknown session: {session_id}")
            return record

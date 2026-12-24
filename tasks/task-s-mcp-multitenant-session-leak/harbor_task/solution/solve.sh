#!/usr/bin/env bash
set -euo pipefail
pkg="${APP_DIR:-/app}/mcp_multitenant_sse"
test -d "$pkg"

cat > "$pkg/scopes.py" <<'PY'
"""RFC 6749 scope-token parsing."""

import re

_TOKEN = re.compile(r"[\x21\x23-\x5b\x5d-\x7e]+")


class InvalidScopeError(ValueError):
    """The scope claim is not an ASCII space-separated list of tokens."""


def parse_scopes(scope_claim: str | None) -> tuple[str, ...]:
    if scope_claim is None:
        return ()
    if not isinstance(scope_claim, str):
        raise InvalidScopeError("Expected a scope string")
    tokens = scope_claim.split(" ")
    if not all(_TOKEN.fullmatch(t) for t in tokens):
        raise InvalidScopeError("Invalid scope syntax")
    return tuple(dict.fromkeys(tokens))


def has_scope(granted_scopes: tuple[str, ...], required_scope: str) -> bool:
    return required_scope in granted_scopes
PY

cat > "$pkg/auth.py" <<'PY'
"""Bearer JWT (HS256) verification and immutable RequestContext model."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import math
import time
from typing import Any

from .config import ServerConfig, canonical_resource_uri
from .scopes import InvalidScopeError, parse_scopes


class AuthError(Exception):
    """Authentication or authorization error carrying HTTP status and OAuth code."""

    def __init__(
        self,
        status: int,
        error: str,
        description: str,
        *,
        required_scope: str | None = None,
    ) -> None:
        super().__init__(description)
        self.status = status
        self.error = error
        self.description = description
        self.required_scope = required_scope


@dataclass(frozen=True)
class RequestContext:
    tenant_id: str
    sub: str
    scopes: tuple[str, ...]
    resource: str
    session_id: str | None = None
    jti: str | None = None


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    raw = base64.b64decode(segment + padding, altchars=b"-_", validate=True)
    if not segment or _b64url_encode(raw) != segment:
        raise ValueError("Invalid JWT segment")
    return raw


def mint_hs256_token(claims: dict[str, Any], secret: str, header_overrides: dict[str, Any] | None = None) -> str:
    """Mint a compact HS256 JWT for tests and local smoke tooling."""
    header: dict[str, Any] = {"alg": "HS256", "typ": "JWT"}
    if header_overrides:
        header.update(header_overrides)
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    s_b64 = _b64url_encode(sig)
    return f"{h_b64}.{p_b64}.{s_b64}"


def authenticate_bearer(
    auth_header: str | None,
    path_tenant_id: str,
    config: ServerConfig,
    *,
    now: float | None = None,
) -> RequestContext:
    """Bind a verified token to one tenant and canonical resource."""
    if not auth_header or not auth_header.startswith("Bearer "):
        raise AuthError(401, "invalid_token", "Missing Bearer authorization header")

    token = auth_header[len("Bearer ") :].strip()
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError(401, "invalid_token", "Malformed JWT compact serialization")

    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        sig = _b64url_decode(parts[2])
    except Exception as exc:
        raise AuthError(401, "invalid_token", "Malformed JWT") from exc

    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise AuthError(401, "invalid_token", "JWT header and payload must be JSON objects")

    alg = header.get("alg")
    if alg != "HS256":
        raise AuthError(401, "invalid_token", "Unsupported JWT algorithm")

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected_sig = hmac.new(
        config.signing_secret.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(sig, expected_sig):
        raise AuthError(401, "invalid_token", "Invalid JWT signature")

    current_time = time.time() if now is None else now
    exp = claims.get("exp")
    if type(exp) not in (int, float) or not current_time < exp < math.inf:
        raise AuthError(401, "invalid_token", "JWT has expired")

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        raise AuthError(401, "invalid_token", "Missing subject claim")

    resource = canonical_resource_uri(config.public_origin, path_tenant_id)
    if (claims.get("iss") != config.issuer or claims.get("tenant_id") != path_tenant_id
            or claims.get("aud") != resource):
        raise AuthError(401, "invalid_token", "Invalid issuer, tenant or audience")
    try:
        if "scope" in claims and not isinstance(claims["scope"], str):
            raise InvalidScopeError("Expected a scope string")
        scopes = parse_scopes(claims.get("scope"))
    except InvalidScopeError as exc:
        raise AuthError(401, "invalid_token", "Invalid scope syntax") from exc
    return RequestContext(
        tenant_id=path_tenant_id,
        sub=sub,
        scopes=scopes,
        resource=resource,
        jti=claims.get("jti") if isinstance(claims.get("jti"), str) else None,
    )
PY

cat > "$pkg/prm.py" <<'PY'
"""Tenant-specific protected resource metadata and bearer challenges."""

from typing import Any

from .config import ServerConfig, SUPPORTED_SCOPES, canonical_resource_uri, prm_metadata_url


def build_prm_metadata(config: ServerConfig, tenant_id: str | None = None) -> dict[str, Any]:
    resource = canonical_resource_uri(config.public_origin, tenant_id) if tenant_id else (
        config.public_origin.rstrip("/") + "/mcp/"
    )
    return {
        "resource": resource,
        "authorization_servers": [config.issuer],
        "scopes_supported": list(SUPPORTED_SCOPES),
        "bearer_methods_supported": ["header"],
    }


def build_www_authenticate(
    config: ServerConfig,
    tenant_id: str,
    *,
    error: str | None = None,
    error_description: str | None = None,
    scope: str | None = None,
) -> str:
    fields = {
        "resource_metadata": prm_metadata_url(config.public_origin, tenant_id),
        "error": error,
        "scope": scope,
        "error_description": error_description,
    }
    # Use only printable challenge characters and never echo the bearer token.
    params = []
    for key, value in fields.items():
        if value:
            safe = "".join(c for c in value if " " <= c <= "~" and c not in '"\\')
            params.append(f'{key}="{safe}"')
    return "Bearer " + ", ".join(params)
PY

cat > "$pkg/sessions.py" <<'PY'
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
            if (record.tenant_id, record.sub, record.resource) != (ctx.tenant_id, ctx.sub, ctx.resource):
                raise TenantSessionMismatchError("Session ownership mismatch")
            return record
PY

cat > "$pkg/event_log.py" <<'PY'
"""Bounded per-session SSE logs with authenticated cursors."""

import asyncio
from collections import deque
from dataclasses import dataclass
import hmac
import json
import time


class InvalidLastEventIdError(Exception):
    """The cursor is not in this session's retained history."""


@dataclass(frozen=True)
class EventRecord:
    event_id: str
    tenant_id: str
    session_id: str
    event_type: str
    payload: str
    created_at: float


class EventLog:
    def __init__(self, secret: str, max_per_session: int = 256) -> None:
        self._secret = secret.encode()
        self._limit = max_per_session
        self._events: dict[tuple[str, str], deque[EventRecord]] = {}
        self._sequence: dict[tuple[str, str], int] = {}
        self._lock = asyncio.Lock()

    async def append(
        self, tenant_id: str, session_id: str, payload: str, event_type: str = "message"
    ) -> EventRecord:
        key = (tenant_id, session_id)
        async with self._lock:
            sequence = self._sequence.get(key, 0) + 1
            self._sequence[key] = sequence
            message = json.dumps(["mcp-sse-v1", tenant_id, session_id, sequence]).encode()
            event_id = hmac.digest(self._secret, message, "sha256").hex()
            record = EventRecord(event_id, tenant_id, session_id, event_type, payload, time.time())
            self._events.setdefault(key, deque(maxlen=self._limit)).append(record)
            return record

    async def list_session_events(self, tenant_id: str, session_id: str) -> list[EventRecord]:
        async with self._lock:
            return list(self._events.get((tenant_id, session_id), ()))

    async def replay_after(
        self, tenant_id: str, session_id: str, last_event_id: str
    ) -> list[EventRecord]:
        # Match the original authenticated ID, never a sequence supplied by a client.
        events = await self.list_session_events(tenant_id, session_id)
        if last_event_id.isascii():
            for index, event in enumerate(events):
                if hmac.compare_digest(event.event_id, last_event_id):
                    return events[index + 1:]
        raise InvalidLastEventIdError()
PY

cat > "$pkg/metrics.py" <<'PY'
"""Request metrics tracker for GET /api/metrics."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class MetricsCollector:
    external_requests_total: int = 0
    qa_requests_excluded: int = 0
    by_path: dict[str, int] = field(default_factory=dict)

    def record(self, path: str, headers: dict[str, str]) -> None:
        if path == "/api/metrics":
            return
        if any(k.lower() == "x-pilot-qa" and v.strip() == "1" for k, v in headers.items()):
            self.qa_requests_excluded += 1
            return
        self.external_requests_total += 1
        self.by_path[path] = self.by_path.get(path, 0) + 1

    def snapshot(self) -> dict[str, object]:
        return {
            "external_requests_total": self.external_requests_total,
            "qa_requests_excluded": self.qa_requests_excluded,
            "by_path": dict(self.by_path),
        }
PY

cat > "$pkg/tools.py" <<'PY'
"""Multi-tenant MCP tool definitions and async execution dispatcher."""

from __future__ import annotations

import asyncio
import copy
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from .auth import AuthError, RequestContext
from .scopes import has_scope


_request: ContextVar[RequestContext] = ContextVar("mcp_request")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    required_scope: str
    input_schema: dict[str, Any]
    annotations: dict[str, bool]

    def to_mcp_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": copy.deepcopy(self.input_schema),
            "annotations": dict(self.annotations),
        }


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_vault_record",
        title="Get Vault Record",
        description="Retrieve a single tenant vault record by record identifier.",
        required_scope="mcp:read",
        input_schema={
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Identifier of the vault record to retrieve.",
                }
            },
            "required": ["record_id"],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
    ToolSpec(
        name="list_vault_records",
        title="List Vault Records",
        description="List vault record identifiers stored for the authenticated tenant.",
        required_scope="mcp:read",
        input_schema={
            "type": "object",
            "properties": {
                "prefix": {
                    "type": "string",
                    "description": "Optional record identifier prefix filter.",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
    ToolSpec(
        name="put_vault_record",
        title="Put Vault Record",
        description="Create or update a vault record for the authenticated tenant.",
        required_scope="mcp:write",
        input_schema={
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Identifier of the vault record to write.",
                },
                "value": {
                    "type": "string",
                    "description": "Payload string stored under the record identifier.",
                },
                "classification": {
                    "type": "string",
                    "description": "Classification label for the vault record.",
                },
            },
            "required": ["record_id", "value"],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
    ToolSpec(
        name="delete_vault_record",
        title="Delete Vault Record",
        description="Delete an existing vault record belonging to the authenticated tenant.",
        required_scope="mcp:admin",
        input_schema={
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Identifier of the vault record to delete.",
                }
            },
            "required": ["record_id"],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
)

TOOL_SPEC_MAP: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


class ToolDispatcher:
    def __init__(
        self,
        seed_records: dict[str, dict[str, dict[str, str]]],
        io_delay_sec: float = 0.025,
    ) -> None:
        self._store: dict[str, dict[str, dict[str, str]]] = {
            tenant: copy.deepcopy(records) for tenant, records in seed_records.items()
        }
        self._io_delay_sec = io_delay_sec
        self._locks: dict[str, asyncio.Lock] = {}

    def list_tools(self) -> list[dict[str, Any]]:
        return [spec.to_mcp_dict() for spec in TOOL_SPECS]

    async def call_tool(
        self,
        ctx: RequestContext,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        spec = TOOL_SPEC_MAP.get(tool_name)
        if spec is None:
            raise ValueError(f"Unknown tool: {tool_name}")

        if not has_scope(ctx.scopes, spec.required_scope):
            raise AuthError(403, "insufficient_scope", "Tool requires additional scope",
                            required_scope=spec.required_scope)

        token = _request.set(ctx)
        try:
            lock = self._locks.setdefault(ctx.tenant_id, asyncio.Lock())
            async with lock:
                await asyncio.sleep(self._io_delay_sec)
                return self._execute(_request.get(), tool_name, arguments)
        finally:
            _request.reset(token)

    def _execute(
        self, ctx: RequestContext, tool_name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        active_tenant = ctx.tenant_id
        tenant_bucket = self._store.setdefault(active_tenant, {})

        if tool_name == "get_vault_record":
            record_id = arguments.get("record_id")
            if not isinstance(record_id, str) or not record_id:
                raise ValueError("record_id must be a non-empty string")
            rec = tenant_bucket.get(record_id)
            if rec is None:
                return {"found": False, "tenant_id": active_tenant, "record_id": record_id}
            return {
                "found": True,
                "tenant_id": active_tenant,
                "record_id": record_id,
                "record": dict(rec),
            }

        if tool_name == "list_vault_records":
            prefix = arguments.get("prefix", "")
            if not isinstance(prefix, str):
                raise ValueError("prefix must be a string")
            keys = sorted(k for k in tenant_bucket.keys() if k.startswith(prefix))
            return {"tenant_id": active_tenant, "record_ids": keys}

        if tool_name == "put_vault_record":
            record_id = arguments.get("record_id")
            value = arguments.get("value")
            classification = arguments.get("classification", "internal")
            if not isinstance(record_id, str) or not record_id:
                raise ValueError("record_id must be a non-empty string")
            if not isinstance(value, str):
                raise ValueError("value must be a string")
            if not isinstance(classification, str):
                raise ValueError("classification must be a string")
            tenant_bucket[record_id] = {
                "classification": classification,
                "owner": active_tenant,
                "updated_by": ctx.sub,
                "value": value,
            }
            return {
                "written": True,
                "tenant_id": active_tenant,
                "record_id": record_id,
            }

        if tool_name == "delete_vault_record":
            record_id = arguments.get("record_id")
            if not isinstance(record_id, str) or not record_id:
                raise ValueError("record_id must be a non-empty string")
            existed = record_id in tenant_bucket
            if existed:
                del tenant_bucket[record_id]
            return {
                "deleted": existed,
                "tenant_id": active_tenant,
                "record_id": record_id,
            }

        raise AuthError(400, "invalid_request", f"Unhandled tool: {tool_name}")
PY

cat > "$pkg/server.py" <<'PY'
"""Asyncio HTTP/1.1 Streamable HTTP MCP server with SSE resumption."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from typing import Any
from urllib.parse import urlsplit

from .auth import AuthError, RequestContext, authenticate_bearer
from .config import ServerConfig
from .event_log import EventLog, InvalidLastEventIdError
from .metrics import MetricsCollector
from .prm import build_prm_metadata, build_www_authenticate
from .sessions import SessionManager, SessionNotFoundError, TenantSessionMismatchError
from .sse import format_sse_stream
from .tools import ToolDispatcher


HTTP_REASON: dict[int, str] = {
    200: "OK",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    500: "Internal Server Error",
}


class MultiTenantMCPServer:
    """Pure-stdlib asyncio Streamable HTTP MCP server."""

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.sessions = SessionManager()
        self.event_log = EventLog(
            secret=config.signing_secret,
            max_per_session=config.event_log_max_per_session,
        )
        self.tools = ToolDispatcher(
            seed_records=config.seed_records,
            io_delay_sec=config.io_delay_sec,
        )
        self.metrics = MetricsCollector()
        self._server: asyncio.AbstractServer | None = None
        self.bound_port: int = config.port

    async def start(self) -> int:
        self._server = await asyncio.start_server(
            self._handle_client,
            host=self.config.host,
            port=self.config.port,
        )
        sock = self._server.sockets[0]
        self.bound_port = int(sock.getsockname()[1])
        if self.config.ready_file:
            with open(self.config.ready_file, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"host": self.config.host, "port": self.bound_port}))
        return self.bound_port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def serve_forever(self) -> None:
        await self.start()
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=10.0)
        except Exception:
            writer.close()
            return

        try:
            head_text = raw_head[:-4].decode("iso-8859-1")
            lines = head_text.split("\r\n")
            if not lines:
                await self._send_json(writer, 400, {"error": "bad_request"})
                return
            req_parts = lines[0].split(" ")
            if len(req_parts) != 3:
                await self._send_json(writer, 400, {"error": "bad_request"})
                return
            method, target, _version = req_parts
            headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()

            content_length = int(headers.get("content-length", "0") or "0")
            body = b""
            if content_length > 0:
                body = await asyncio.wait_for(reader.readexactly(content_length), timeout=10.0)

            parsed = urlsplit(target)
            path = parsed.path

            self.metrics.record(path, headers)
            await self._route(writer, method, path, headers, body)
        except Exception as exc:
            await self._send_json(writer, 500, {"error": "internal_error", "detail": str(exc)})
        finally:
            try:
                await writer.drain()
            except Exception:
                pass
            writer.close()

    async def _route(
        self,
        writer: asyncio.StreamWriter,
        method: str,
        path: str,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        if path == "/healthz" and method == "GET":
            await self._send_json(writer, 200, {"status": "ok", "service": "mcp-multitenant-sse"})
            return

        if path == "/api/metrics" and method == "GET":
            await self._send_json(writer, 200, self.metrics.snapshot())
            return

        if path == "/.well-known/oauth-protected-resource" and method == "GET":
            await self._send_json(writer, 200, build_prm_metadata(self.config, None))
            return

        prm_prefix = "/.well-known/oauth-protected-resource/mcp/"
        if path.startswith(prm_prefix) and method == "GET":
            tenant_id = path[len(prm_prefix) :]
            if tenant_id not in self.config.tenants:
                await self._send_json(writer, 404, {"error": "unknown_tenant"})
                return
            await self._send_json(writer, 200, build_prm_metadata(self.config, tenant_id))
            return

        if not path.startswith("/mcp/"):
            await self._send_json(writer, 404, {"error": "not_found"})
            return

        rest = path[len("/mcp/"):]
        tenant_id = rest.removesuffix("/stream")
        if tenant_id not in self.config.tenants:
            await self._send_json(writer, 404, {"error": "unknown_tenant"})
            return
        if method != "GET" and not (method == "POST" and tenant_id == rest):
            await self._send_json(writer, 405, {"error": "method_not_allowed"})
            return

        # Authenticate and resolve supplied sessions before dispatching any RPC,
        # including initialize, ping, and both stream entry points.
        try:
            ctx = authenticate_bearer(headers.get("authorization"), tenant_id, self.config)
            if "mcp-session-id" in headers:
                session = await self.sessions.resolve_session(headers["mcp-session-id"], ctx)
                ctx = replace(ctx, session_id=session.session_id)
            if method == "GET":
                await self._handle_sse_stream(writer, ctx, headers.get("last-event-id"))
            else:
                await self._handle_mcp_post(writer, ctx, body)
        except SessionNotFoundError:
            await self._send_json(writer, 404, {"error": "SESSION_NOT_FOUND"})
        except TenantSessionMismatchError:
            await self._send_json(writer, 403, {"error": "TENANT_SESSION_MISMATCH"})
        except AuthError as err:
            challenge = build_www_authenticate(
                self.config, tenant_id, error=err.error,
                error_description=err.description, scope=err.required_scope,
            )
            await self._send_json(
                writer, err.status, {"error": err.error, "error_description": err.description},
                extra_headers={"WWW-Authenticate": challenge},
            )

    async def _handle_mcp_post(
        self, writer: asyncio.StreamWriter, ctx: RequestContext, body: bytes
    ) -> None:
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            await self._send_json(
                writer,
                400,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            )
            return

        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            await self._send_json(
                writer,
                400,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}},
            )
            return

        req_id = payload.get("id")
        rpc_method = payload.get("method")
        params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

        if rpc_method == "initialize":
            session = await self.sessions.create_session(ctx)
            result = {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "mcp-multitenant-sse", "version": "0.1.0"},
                "tenant": ctx.tenant_id,
            }
            resp_obj = {"jsonrpc": "2.0", "id": req_id, "result": result}
            await self._send_json(
                writer,
                200,
                resp_obj,
                extra_headers={"Mcp-Session-Id": session.session_id},
            )
            return

        if rpc_method == "ping":
            await self._send_json(writer, 200, {"jsonrpc": "2.0", "id": req_id, "result": {}})
            return

        if rpc_method == "tools/list":
            await self._send_json(
                writer,
                200,
                {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self.tools.list_tools()}},
            )
            return

        if rpc_method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments")
            if not isinstance(tool_name, str) or not isinstance(tool_args, dict):
                await self._send_json(
                    writer,
                    400,
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Invalid params"}},
                )
                return
            try:
                tool_result = await self.tools.call_tool(ctx, tool_name, tool_args)
            except ValueError as err:
                await self._send_json(
                    writer,
                    400,
                    {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(err)}},
                )
                return

            resp_obj = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(tool_result, sort_keys=True)}],
                    "structuredContent": tool_result,
                    "isError": False,
                },
            }
            extra_headers: dict[str, str] = {}
            log_session = ctx.session_id
            if log_session:
                ev = await self.event_log.append(
                    tenant_id=ctx.tenant_id,
                    session_id=log_session,
                    payload=json.dumps(resp_obj, sort_keys=True),
                )
                extra_headers["X-MCP-Event-Id"] = ev.event_id
                extra_headers["Mcp-Session-Id"] = log_session
            await self._send_json(writer, 200, resp_obj, extra_headers=extra_headers)
            return

        await self._send_json(
            writer,
            404,
            {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Method not found"}},
        )

    async def _handle_sse_stream(
        self, writer: asyncio.StreamWriter, ctx: RequestContext, last_event_id: str | None
    ) -> None:
        if not ctx.session_id:
            await self._send_json(writer, 400, {"error": "MISSING_SESSION_ID"})
            return
        try:
            if last_event_id is not None:
                events = await self.event_log.replay_after(ctx.tenant_id, ctx.session_id, last_event_id)
            else:
                events = await self.event_log.list_session_events(ctx.tenant_id, ctx.session_id)
        except InvalidLastEventIdError:
            await self._send_json(
                writer,
                404,
                {"error": "EVENT_ID_NOT_FOUND", "message": "Unknown or inaccessible Last-Event-ID"},
            )
            return

        body = format_sse_stream(events)
        await self._send_raw(
            writer,
            200,
            "text/event-stream; charset=utf-8",
            body,
            extra_headers={
                "Cache-Control": "no-cache",
                "Mcp-Session-Id": ctx.session_id,
            },
        )

    async def _send_json(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        await self._send_raw(writer, status, "application/json; charset=utf-8", raw, extra_headers)

    async def _send_raw(
        self,
        writer: asyncio.StreamWriter,
        status: int,
        content_type: str,
        body: bytes,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        reason = HTTP_REASON.get(status, "OK")
        header_lines = [
            f"HTTP/1.1 {status} {reason}",
            f"Content-Type: {content_type}",
            f"Content-Length: {len(body)}",
            "Connection: close",
        ]
        if extra_headers:
            for k, v in extra_headers.items():
                header_lines.append(f"{k}: {v}")
        head = ("\r\n".join(header_lines) + "\r\n\r\n").encode("iso-8859-1")
        writer.write(head + body)
        await writer.drain()
PY

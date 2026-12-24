"""Asyncio HTTP/1.1 Streamable HTTP MCP server with SSE resumption."""

from __future__ import annotations

import asyncio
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
        # Starter bug: shared mutable active session across await boundaries
        self._active_session_id: str | None = None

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

        if path.startswith("/mcp/"):
            rest = path[len("/mcp/") :]
            if rest.endswith("/stream"):
                tenant_id = rest[: -len("/stream")]
                if tenant_id not in self.config.tenants:
                    await self._send_json(writer, 404, {"error": "unknown_tenant"})
                    return
                if method != "GET":
                    await self._send_json(writer, 405, {"error": "method_not_allowed"})
                    return
                await self._handle_sse_stream(writer, tenant_id, headers)
                return

            tenant_id = rest
            if tenant_id not in self.config.tenants:
                await self._send_json(writer, 404, {"error": "unknown_tenant"})
                return
            if method == "POST":
                await self._handle_mcp_post(writer, tenant_id, headers, body)
                return
            if method == "GET":
                await self._handle_sse_stream(writer, tenant_id, headers)
                return
            await self._send_json(writer, 405, {"error": "method_not_allowed"})
            return

        await self._send_json(writer, 404, {"error": "not_found"})

    async def _handle_mcp_post(
        self,
        writer: asyncio.StreamWriter,
        tenant_id: str,
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        try:
            ctx = authenticate_bearer(headers.get("authorization"), tenant_id, self.config)
        except AuthError as err:
            www = build_www_authenticate(
                self.config,
                tenant_id,
                error=err.error,
                error_description=err.description,
                scope=err.required_scope,
            )
            await self._send_json(
                writer,
                err.status,
                {"error": err.error, "error_description": err.description},
                extra_headers={"WWW-Authenticate": www},
            )
            return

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

        session_id = headers.get("mcp-session-id")
        if session_id:
            try:
                session = await self.sessions.resolve_session(session_id, ctx)
            except SessionNotFoundError:
                await self._send_json(
                    writer,
                    404,
                    {"error": "SESSION_NOT_FOUND", "message": "Unknown MCP session"},
                )
                return
            except TenantSessionMismatchError:
                await self._send_json(
                    writer,
                    403,
                    {"error": "TENANT_SESSION_MISMATCH", "message": "Session belongs to another tenant or subject"},
                )
                return
            ctx = RequestContext(
                tenant_id=ctx.tenant_id,
                sub=ctx.sub,
                scopes=ctx.scopes,
                resource=ctx.resource,
                session_id=session.session_id,
                jti=ctx.jti,
            )
            self._active_session_id = session.session_id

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
            except AuthError as err:
                www = build_www_authenticate(
                    self.config,
                    tenant_id,
                    error=err.error,
                    error_description=err.description,
                    scope=err.required_scope,
                )
                await self._send_json(
                    writer,
                    err.status,
                    {"error": err.error, "error_description": err.description},
                    extra_headers={"WWW-Authenticate": www},
                )
                return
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
            log_session = self._active_session_id or ctx.session_id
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
        self,
        writer: asyncio.StreamWriter,
        tenant_id: str,
        headers: dict[str, str],
    ) -> None:
        try:
            ctx = authenticate_bearer(headers.get("authorization"), tenant_id, self.config)
        except AuthError as err:
            www = build_www_authenticate(
                self.config,
                tenant_id,
                error=err.error,
                error_description=err.description,
                scope=err.required_scope,
            )
            await self._send_json(
                writer,
                err.status,
                {"error": err.error, "error_description": err.description},
                extra_headers={"WWW-Authenticate": www},
            )
            return

        session_id = headers.get("mcp-session-id")
        if not session_id:
            await self._send_json(
                writer,
                400,
                {"error": "MISSING_SESSION_ID", "message": "Mcp-Session-Id header is required"},
            )
            return

        try:
            session = await self.sessions.resolve_session(session_id, ctx)
        except SessionNotFoundError:
            await self._send_json(
                writer,
                404,
                {"error": "SESSION_NOT_FOUND", "message": "Unknown MCP session"},
            )
            return
        except TenantSessionMismatchError:
            await self._send_json(
                writer,
                403,
                {"error": "TENANT_SESSION_MISMATCH", "message": "Session belongs to another tenant or subject"},
            )
            return

        last_event_id = headers.get("last-event-id")
        try:
            if last_event_id is not None:
                events = await self.event_log.replay_after(ctx.tenant_id, session.session_id, last_event_id)
            else:
                events = await self.event_log.list_session_events(ctx.tenant_id, session.session_id)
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
                "Mcp-Session-Id": session.session_id,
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

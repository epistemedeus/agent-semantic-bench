"""HTTP/1.1 Streamable HTTP and SSE MCP Server."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from .cache import ToolResultCache
from .chunked import FrameTruncationError, PayloadTooLargeError, read_request_body
from .mcp_tools import BackendTransientError, RecordStore, TOOL_DEFINITIONS, ToolValidationError
from .metrics import MetricsCollector
from .sse import EventLog, format_sse_event


class MCPServerState:
    """Shared server state across HTTP worker threads."""

    def __init__(self) -> None:
        self.store = RecordStore()
        self.cache = ToolResultCache()
        self.events = EventLog()
        self.metrics = MetricsCollector()


class SSEMCPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SSEMCPServer/1.0"

    @property
    def state(self) -> MCPServerState:
        return self.server.mcp_state  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _headers_dict(self) -> Dict[str, str]:
        return {k: v for k, v in self.headers.items()}

    def _session_id(self) -> str:
        sid = self.headers.get("Mcp-Session-Id", "").strip()
        return sid if sid else "default"

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_sse(
        self,
        status: int,
        blocks: List[str],
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        body = "".join(blocks).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        hdrs = self._headers_dict()

        if parsed.path == "/healthz":
            self.state.metrics.record_request(hdrs, kind="other")
            self._send_json(200, {"status": "ok"})
            return

        if parsed.path == "/api/metrics":
            self._send_json(200, self.state.metrics.snapshot(self.state.store.state_epoch))
            return

        if parsed.path == "/mcp/stream":
            self.state.metrics.record_request(hdrs, kind="sse_replay")
            session_id = self._session_id()
            last_id_raw = self.headers.get("Last-Event-ID")
            if last_id_raw is None:
                qs = parse_qs(parsed.query)
                if "last_event_id" in qs and qs["last_event_id"]:
                    last_id_raw = qs["last_event_id"][0]

            last_event_id: Optional[int] = None
            if last_id_raw is not None and last_id_raw.strip() != "":
                try:
                    last_event_id = int(last_id_raw.strip())
                except ValueError:
                    # BUG: silently ignores invalid Last-Event-ID instead of returning 400
                    last_event_id = None

            events = self.state.events.replay_after(session_id, last_event_id)
            blocks = [format_sse_event(ev.event_id, ev.data, ev.event) for ev in events]
            self._send_sse(200, blocks, extra_headers={"Mcp-Session-Id": session_id})
            return

        self.state.metrics.record_request(hdrs, kind="other")
        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        hdrs = self._headers_dict()

        if parsed.path != "/mcp":
            self.state.metrics.record_request(hdrs, kind="other")
            self._send_json(404, {"error": "not_found"})
            return

        self.state.metrics.record_request(hdrs, kind="mcp")
        session_id = self._session_id()
        accept = self.headers.get("Accept", "")
        wants_sse = "text/event-stream" in accept.lower()

        try:
            raw_body = read_request_body(self.rfile, hdrs)
        except PayloadTooLargeError:
            self._send_json(
                413,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Payload too large"},
                },
                extra_headers={"Mcp-Session-Id": session_id},
            )
            return
        except FrameTruncationError:
            self.state.metrics.record_parse_error(hdrs)
            # BUG: falls back to stale cached tool result with HTTP 200 on truncation!
            stale = self.state.cache.get_stale_fallback()
            if stale is not None:
                self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": None, "result": stale},
                    extra_headers={"Mcp-Session-Id": session_id},
                )
                return
            self._send_json(
                200,
                {"jsonrpc": "2.0", "id": None, "result": {}},
                extra_headers={"Mcp-Session-Id": session_id},
            )
            return

        try:
            text = raw_body.decode("utf-8")
            payload = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.state.metrics.record_parse_error(hdrs)
            # BUG: silently serves stale cache or empty HTTP 200 instead of 400 / -32700!
            stale = self.state.cache.get_stale_fallback()
            if stale is not None:
                self._send_json(
                    200,
                    {"jsonrpc": "2.0", "id": None, "result": stale},
                    extra_headers={"Mcp-Session-Id": session_id},
                )
                return
            self._send_json(
                200,
                {"jsonrpc": "2.0", "id": None, "result": {}},
                extra_headers={"Mcp-Session-Id": session_id},
            )
            return

        if isinstance(payload, list):
            if len(payload) == 0:
                self._send_json(
                    400,
                    {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": "Empty batch request"},
                    },
                    extra_headers={"Mcp-Session-Id": session_id},
                )
                return
            responses: List[Dict[str, Any]] = []
            http_status = 200
            for item in payload:
                st, resp = self._dispatch_rpc(session_id, item)
                if st >= 500:
                    http_status = st
                if resp is not None:
                    responses.append(resp)
            if wants_sse:
                blocks = []
                for resp in responses:
                    ev = self.state.events.append(session_id, json.dumps(resp, ensure_ascii=False))
                    blocks.append(format_sse_event(ev.event_id, ev.data, ev.event))
                self._send_sse(http_status, blocks, extra_headers={"Mcp-Session-Id": session_id})
            else:
                self._send_json(http_status, responses, extra_headers={"Mcp-Session-Id": session_id})
            return

        status, resp = self._dispatch_rpc(session_id, payload)
        if resp is None:
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.send_header("Mcp-Session-Id", session_id)
            self.send_header("Connection", "close")
            self.end_headers()
            return

        if wants_sse:
            ev = self.state.events.append(session_id, json.dumps(resp, ensure_ascii=False))
            block = format_sse_event(ev.event_id, ev.data, ev.event)
            self._send_sse(status, [block], extra_headers={"Mcp-Session-Id": session_id})
        else:
            self._send_json(status, resp, extra_headers={"Mcp-Session-Id": session_id})

    def _dispatch_rpc(
        self,
        session_id: str,
        msg: Any,
    ) -> Tuple[int, Optional[Dict[str, Any]]]:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return (
                400,
                {
                    "jsonrpc": "2.0",
                    "id": msg.get("id") if isinstance(msg, dict) else None,
                    "error": {"code": -32600, "message": "Invalid Request"},
                },
            )

        req_id = msg.get("id")
        method = msg["method"]
        params = msg.get("params") or {}

        if method == "notifications/initialized":
            return (202, None)

        if method == "initialize":
            return (
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "serverInfo": {"name": "sse-mcp-server", "version": "1.0.0"},
                        "capabilities": {"tools": {"listChanged": False}},
                    },
                },
            )

        if method == "tools/list":
            return (
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": TOOL_DEFINITIONS},
                },
            )

        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return (
                    400,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": "Invalid params"},
                    },
                )
            tool_name = params["name"]
            arguments = params.get("arguments", {})
            if not isinstance(arguments, dict):
                return (
                    400,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": "arguments must be an object"},
                    },
                )

            is_ro = self.state.store.is_read_only(tool_name)
            epoch = self.state.store.state_epoch
            cached = self.state.cache.get(session_id, tool_name, arguments, epoch, is_ro)
            if cached is not None:
                self.state.metrics.record_cache_hit()
                return (200, {"jsonrpc": "2.0", "id": req_id, "result": cached})

            self.state.metrics.record_cache_miss()
            try:
                tool_data = self.state.store.call_tool(session_id, tool_name, arguments)
            except ToolValidationError as exc:
                return (
                    400,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": str(exc)},
                    },
                )
            except BackendTransientError:
                # BUG: serves stale cached result with HTTP 200 on backend failure!
                stale = self.state.cache.get_stale_fallback(tool_name)
                if stale is not None:
                    return (200, {"jsonrpc": "2.0", "id": req_id, "result": stale})
                return (
                    503,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32603, "message": "Backend unavailable"},
                    },
                )

            mcp_result = {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(tool_data, ensure_ascii=False),
                    }
                ],
                "structuredContent": tool_data,
                "isError": False,
            }
            self.state.cache.put(session_id, tool_name, arguments, self.state.store.state_epoch, is_ro, mcp_result)
            if not is_ro:
                self.state.cache.invalidate_session(session_id)
            return (200, {"jsonrpc": "2.0", "id": req_id, "result": mcp_result})

        return (
            404,
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            },
        )


def create_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), SSEMCPHandler)
    httpd.mcp_state = MCPServerState()  # type: ignore[attr-defined]
    return httpd

#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG_DIR="${APP_DIR}/sse_mcp_server"

cat <<'PY' > "${PKG_DIR}/metrics.py"
"""Request and cache metrics for /api/metrics."""

from __future__ import annotations

import threading
from typing import Dict


class MetricsCollector:
    """Thread-safe counters exposed on GET /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_external_requests = 0
        self._mcp_requests = 0
        self._sse_replays = 0
        self._parse_errors = 0
        self._cache_hits = 0
        self._cache_misses = 0

    def is_qa_request(self, headers: Dict[str, str]) -> bool:
        for key, val in headers.items():
            if key.lower() == "x-pilot-qa" and val.strip().lower() in ("1", "true"):
                return True
        return False

    def record_request(self, headers: Dict[str, str], kind: str = "other") -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            self._total_external_requests += 1
            if kind == "mcp":
                self._mcp_requests += 1
            elif kind == "sse_replay":
                self._sse_replays += 1

    def record_parse_error(self, headers: Dict[str, str]) -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            self._parse_errors += 1

    def record_cache_hit(self) -> None:
        with self._lock:
            self._cache_hits += 1

    def record_cache_miss(self) -> None:
        with self._lock:
            self._cache_misses += 1

    def snapshot(self, state_epoch: int) -> Dict[str, int]:
        with self._lock:
            return {
                "total_external_requests": self._total_external_requests,
                "mcp_requests": self._mcp_requests,
                "sse_replays": self._sse_replays,
                "parse_errors": self._parse_errors,
                "cache_hits": self._cache_hits,
                "cache_misses": self._cache_misses,
                "state_epoch": state_epoch,
            }
PY

cat <<'PY' > "${PKG_DIR}/chunked.py"
"""HTTP body reading and RFC 9112 chunked transfer framing."""

from __future__ import annotations

from typing import BinaryIO, Mapping


MAX_BODY_BYTES = 1024 * 1024
MAX_LINE_BYTES = 8192


class FrameTruncationError(ValueError):
    """Raised when an HTTP or JSON-RPC frame is truncated or malformed."""


class PayloadTooLargeError(ValueError):
    """Raised when a request payload exceeds MAX_BODY_BYTES."""


def _read_exact(rfile: BinaryIO, count: int) -> bytes:
    """Read exactly count bytes from rfile or raise FrameTruncationError on premature EOF."""
    buf = bytearray()
    remaining = count
    while remaining > 0:
        chunk = rfile.read(remaining)
        if not chunk:
            raise FrameTruncationError(
                f"Premature EOF: expected {count} bytes, received {len(buf)}"
            )
        buf.extend(chunk)
        remaining -= len(chunk)
    return bytes(buf)


def _readline_strict(rfile: BinaryIO, max_len: int = MAX_LINE_BYTES) -> bytes:
    """Read a CRLF-terminated line or raise FrameTruncationError."""
    line = rfile.readline(max_len + 1)
    if not line:
        raise FrameTruncationError("Premature EOF while reading chunked framing line")
    if len(line) > max_len:
        raise FrameTruncationError("Chunked framing line exceeds maximum length")
    if not line.endswith(b"\r\n"):
        raise FrameTruncationError("Chunked framing line missing CRLF terminator")
    return line


def read_request_body(
    rfile: BinaryIO,
    headers: Mapping[str, str],
    max_bytes: int = MAX_BODY_BYTES,
) -> bytes:
    """Read an HTTP/1.1 request body supporting Content-Length or Transfer-Encoding: chunked."""
    te_values: list[str] = []
    cl_values: list[str] = []
    for key, val in headers.items():
        lk = key.lower()
        if lk == "transfer-encoding":
            te_values.append(val.lower())
        elif lk == "content-length":
            cl_values.append(val.strip())

    if te_values:
        codings = [c.strip() for v in te_values for c in v.split(",") if c.strip()]
        if "chunked" in codings:
            if codings[-1] != "chunked":
                raise FrameTruncationError("chunked must be the final transfer-coding")
            return read_chunked_body(rfile, max_bytes=max_bytes)

    if not cl_values:
        return b""

    if len(set(cl_values)) > 1:
        raise FrameTruncationError("Conflicting Content-Length headers")

    cl_raw = cl_values[0]
    if not cl_raw.isdigit():
        raise FrameTruncationError("Invalid Content-Length header")

    length = int(cl_raw)
    if length > max_bytes:
        raise PayloadTooLargeError("Request body exceeds maximum size")

    return _read_exact(rfile, length)


def read_chunked_body(rfile: BinaryIO, max_bytes: int = MAX_BODY_BYTES) -> bytes:
    """Decode an HTTP/1.1 chunked body strictly per RFC 9112 without mid-chunk UTF-8 decoding."""
    out = bytearray()
    while True:
        size_line = _readline_strict(rfile)
        size_part = size_line[:-2].split(b";", 1)[0].strip()
        if not size_part:
            raise FrameTruncationError("Empty chunk size")
        try:
            # Ensure strictly ASCII hex digits (no +/- signs or 0x prefix)
            size_text = size_part.decode("ascii")
        except UnicodeDecodeError as exc:
            raise FrameTruncationError("Non-ASCII chunk size") from exc
        if not all(ch in "0123456789abcdefABCDEF" for ch in size_text):
            raise FrameTruncationError("Invalid hex chunk size")

        chunk_size = int(size_text, 16)
        if chunk_size == 0:
            # Drain optional trailer fields until empty CRLF line
            while True:
                trailer = _readline_strict(rfile)
                if trailer == b"\r\n":
                    break
            return bytes(out)

        if len(out) + chunk_size > max_bytes:
            raise PayloadTooLargeError("Chunked request body exceeds maximum size")

        chunk_bytes = _read_exact(rfile, chunk_size)
        crlf = _read_exact(rfile, 2)
        if crlf != b"\r\n":
            raise FrameTruncationError("Chunk data missing trailing CRLF")
        out.extend(chunk_bytes)
PY

cat <<'PY' > "${PKG_DIR}/sse.py"
"""Server-Sent Events (SSE) formatting, parsing, and per-session Last-Event-ID replay."""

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
    """Format a single SSE event block with proper multi-line data continuation."""
    normalized = data.replace("\r\n", "\n").replace("\r", "\n")
    data_lines = "".join(f"data: {line}\n" for line in normalized.split("\n"))
    return f"id: {event_id}\nevent: {event_type}\n{data_lines}\n"


def parse_sse_stream(raw: bytes) -> List[SSEEvent]:
    """Parse an SSE byte stream into SSEEvent objects, rejecting unterminated trailing frames."""
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise SSEFramingError("Invalid UTF-8 in SSE stream") from exc

    if not text:
        return []

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    events: List[SSEEvent] = []
    has_fields = False
    current_id: Optional[int] = None
    current_event = "message"
    data_parts: List[str] = []

    def flush_event() -> None:
        nonlocal has_fields, current_id, current_event, data_parts
        if has_fields:
            events.append(
                SSEEvent(
                    event_id=current_id if current_id is not None else 0,
                    event=current_event,
                    data="\n".join(data_parts),
                )
            )
        has_fields = False
        current_id = None
        current_event = "message"
        data_parts = []

    # When normalized ends with "\n", split("\n") has a trailing empty string representing EOF.
    ends_with_newline = normalized.endswith("\n")
    iter_lines = lines[:-1] if ends_with_newline else lines

    for line in iter_lines:
        if line == "":
            flush_event()
            continue
        if line.startswith(":"):
            continue
        if ":" in line:
            field, value = line.split(":", 1)
            if value.startswith(" "):
                value = value[1:]
        else:
            field, value = line, ""

        has_fields = True
        if field == "id":
            try:
                current_id = int(value)
            except ValueError as exc:
                raise SSEFramingError(f"Invalid SSE event id: {value}") from exc
        elif field == "event":
            current_event = value or "message"
        elif field == "data":
            data_parts.append(value)

    if has_fields:
        raise SSEFramingError("Unterminated trailing SSE frame without blank-line terminator")

    return events


class EventLog:
    """Thread-safe per-session SSE event store with strict Last-Event-ID replay."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_ids: Dict[str, int] = {}
        self._sessions: Dict[str, List[SSEEvent]] = {}

    def append(self, session_id: str, data: str, event_type: str = "message") -> SSEEvent:
        with self._lock:
            next_id = self._next_ids.get(session_id, 1)
            ev = SSEEvent(event_id=next_id, event=event_type, data=data)
            self._next_ids[session_id] = next_id + 1
            self._sessions.setdefault(session_id, []).append(ev)
            return ev

    def replay_after(self, session_id: str, last_event_id: Optional[int]) -> List[SSEEvent]:
        with self._lock:
            events = self._sessions.get(session_id, [])
            if last_event_id is None:
                return list(events)
            return [ev for ev in events if ev.event_id > last_event_id]
PY

cat <<'PY' > "${PKG_DIR}/cache.py"
"""Epoch-aware, session-isolated, read-only tool result cache."""

from __future__ import annotations

import copy
import json
import threading
from typing import Any, Dict, Optional, Tuple


CacheKey = Tuple[str, str, str, int]


def canonical_arguments(arguments: Dict[str, Any]) -> str:
    return json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ToolResultCache:
    """Thread-safe read-only tool result cache keyed by (session_id, tool_name, canonical_args, state_epoch)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._store: Dict[CacheKey, Dict[str, Any]] = {}

    def get(
        self,
        session_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        state_epoch: int,
        is_read_only: bool,
    ) -> Optional[Dict[str, Any]]:
        if not is_read_only:
            return None
        key: CacheKey = (session_id, tool_name, canonical_arguments(arguments), state_epoch)
        with self._lock:
            hit = self._store.get(key)
            return copy.deepcopy(hit) if hit is not None else None

    def put(
        self,
        session_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        state_epoch: int,
        is_read_only: bool,
        result: Dict[str, Any],
    ) -> None:
        if not is_read_only:
            return
        key: CacheKey = (session_id, tool_name, canonical_arguments(arguments), state_epoch)
        with self._lock:
            self._store[key] = copy.deepcopy(result)

    def invalidate_session(self, session_id: str) -> None:
        with self._lock:
            stale_keys = [k for k in self._store if k[0] == session_id]
            for k in stale_keys:
                del self._store[k]

    def get_stale_fallback(self, tool_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        # Never serve stale cached results on transport, parse, or backend errors.
        return None
PY

cat <<'PY' > "${PKG_DIR}/server.py"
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
                cleaned = last_id_raw.strip()
                if not cleaned.isdigit():
                    self._send_json(
                        400,
                        {"error": "invalid_last_event_id"},
                        extra_headers={"Mcp-Session-Id": session_id},
                    )
                    return
                last_event_id = int(cleaned)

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
        except FrameTruncationError as exc:
            self.state.metrics.record_parse_error(hdrs)
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                },
                extra_headers={"Mcp-Session-Id": session_id},
            )
            return

        if not raw_body:
            self.state.metrics.record_parse_error(hdrs)
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error: empty request body"},
                },
                extra_headers={"Mcp-Session-Id": session_id},
            )
            return

        try:
            text = raw_body.decode("utf-8", errors="strict")
            payload = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.state.metrics.record_parse_error(hdrs)
            self._send_json(
                400,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                },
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
            if is_ro:
                epoch = self.state.store.state_epoch
                cached = self.state.cache.get(session_id, tool_name, arguments, epoch, True)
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
            if is_ro:
                self.state.cache.put(
                    session_id,
                    tool_name,
                    arguments,
                    self.state.store.state_epoch,
                    True,
                    mcp_result,
                )
            else:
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
PY

chmod +x "${PKG_DIR}/__main__.py" 2>/dev/null || true

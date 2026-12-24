"""Pure Python stdlib asyncio Streamable HTTP MCP server."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from .batch import BatchDispatcher
from .metrics import MetricsCollector
from .protocol import ERR_INVALID_REQUEST, ERR_PARSE, make_error
from .sse import format_sse_frames
from .tools import ToolRegistry

STATUS_PHRASES: dict[int, str] = {
    200: "OK",
    202: "Accepted",
    204: "No Content",
    400: "Bad Request",
    404: "Not Found",
    405: "Method Not Allowed",
    500: "Internal Server Error",
}


async def _read_chunked_body(reader: asyncio.StreamReader) -> bytes:
    chunks: list[bytes] = []
    while True:
        size_line = await reader.readline()
        if not size_line:
            raise ValueError("Truncated chunked body")
        size_str = size_line.decode("ascii", errors="strict").split(";", 1)[0].strip()
        chunk_size = int(size_str, 16)
        if chunk_size == 0:
            while True:
                trailer = await reader.readline()
                if not trailer or trailer in (b"\r\n", b"\n"):
                    break
            break
        data = await reader.readexactly(chunk_size)
        chunks.append(data)
        crlf = await reader.readexactly(2)
        if crlf != b"\r\n":
            raise ValueError("Invalid chunk terminator")
    return b"".join(chunks)


async def _read_http_request(
    reader: asyncio.StreamReader,
) -> tuple[str, str, dict[str, str], bytes] | None:
    request_line = await reader.readline()
    if not request_line:
        return None
    parts = request_line.decode("latin-1").strip().split(" ")
    if len(parts) < 2:
        raise ValueError("Malformed HTTP request line")
    method, target = parts[0].upper(), parts[1]
    headers: dict[str, str] = {}
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break
        decoded = line.decode("latin-1").strip()
        if ":" in decoded:
            key, val = decoded.split(":", 1)
            headers[key.strip().lower()] = val.strip()

    body = b""
    if headers.get("transfer-encoding", "").lower() == "chunked":
        body = await _read_chunked_body(reader)
    elif "content-length" in headers:
        length = int(headers["content-length"])
        if length > 0:
            body = await reader.readexactly(length)
    return method, target, headers, body


def _build_http_response(
    status: int,
    body: bytes,
    content_type: str | None = "application/json; charset=utf-8",
    extra_headers: dict[str, str] | None = None,
) -> bytes:
    phrase = STATUS_PHRASES.get(status, "OK")
    lines = [f"HTTP/1.1 {status} {phrase}"]
    if content_type is not None:
        lines.append(f"Content-Type: {content_type}")
    lines.append(f"Content-Length: {len(body)}")
    lines.append("Connection: close")
    if extra_headers:
        for k, v in extra_headers.items():
            lines.append(f"{k}: {v}")
    head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
    return head + body


class MCPBatchServer:
    """Async HTTP/1.1 server exposing /healthz, /api/metrics, and /mcp."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8000) -> None:
        self.host = host
        self.port = port
        self.tools = ToolRegistry()
        self.metrics = MetricsCollector()
        self.dispatcher = BatchDispatcher(self.tools, self.metrics)
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> int:
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        sockets = self._server.sockets or []
        if sockets:
            self.port = sockets[0].getsockname()[1]
        return self.port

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
            parsed = await _read_http_request(reader)
            if parsed is None:
                return
            method, target, headers, body = parsed
            path = target.split("?", 1)[0]

            if method == "GET" and path == "/healthz":
                resp = _build_http_response(
                    200,
                    json.dumps({"status": "ok", "service": "mcp-batch-server"}).encode("utf-8"),
                )
                writer.write(resp)
                await writer.drain()
                return

            if method == "GET" and path == "/api/metrics":
                resp = _build_http_response(
                    200,
                    json.dumps(self.metrics.snapshot(), sort_keys=True).encode("utf-8"),
                )
                writer.write(resp)
                await writer.drain()
                return

            if path == "/mcp":
                if method != "POST":
                    resp = _build_http_response(
                        405,
                        json.dumps({"error": "Method Not Allowed"}).encode("utf-8"),
                    )
                    writer.write(resp)
                    await writer.drain()
                    return
                resp = await self._handle_mcp_post(headers, body)
                writer.write(resp)
                await writer.drain()
                return

            resp = _build_http_response(
                404,
                json.dumps({"error": "Not Found"}).encode("utf-8"),
            )
            writer.write(resp)
            await writer.drain()
        except Exception as exc:
            err_body = json.dumps(make_error(None, ERR_INVALID_REQUEST, str(exc))).encode("utf-8")
            writer.write(_build_http_response(400, err_body))
            await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def _handle_mcp_post(self, headers: dict[str, str], body: bytes) -> bytes:
        wants_sse = "text/event-stream" in headers.get("accept", "").lower()
        try:
            payload: Any = json.loads(body.decode("utf-8"))
        except Exception:
            self.metrics.record_http_request(headers, is_batch=False, is_sse=False)
            self.metrics.record_error(headers)
            err = make_error(None, ERR_PARSE, "Parse error: invalid JSON")
            return _build_http_response(400, json.dumps(err).encode("utf-8"))

        is_batch = isinstance(payload, list)
        self.metrics.record_http_request(headers, is_batch=is_batch, is_sse=wants_sse)

        if is_batch:
            status, result = await self.dispatcher.dispatch_batch(payload, headers)
        else:
            status, result = await self.dispatcher.dispatch_single(payload, headers)

        if result is None:
            return _build_http_response(status, b"", content_type=None)

        if wants_sse and status == 200:
            sse_bytes = format_sse_frames(result)
            return _build_http_response(
                200,
                sse_bytes,
                content_type="text/event-stream; charset=utf-8",
                extra_headers={"Cache-Control": "no-cache"},
            )

        return _build_http_response(status, json.dumps(result).encode("utf-8"))

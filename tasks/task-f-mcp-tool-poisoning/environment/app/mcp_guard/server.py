"""Stdlib HTTP + JSON-RPC 2.0 server for the MCP security gateway."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any

from .registry import ToolRegistry


class MCPGuardHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler_cls: type[BaseHTTPRequestHandler]):
        super().__init__(server_address, handler_cls)
        self.registry = ToolRegistry()


class MCPGuardHandler(BaseHTTPRequestHandler):
    server: MCPGuardHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            obj = json.loads(raw.decode("utf-8"))
        except Exception:
            return None
        return obj if isinstance(obj, dict) else None

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {"status": "ok"})
            return
        if self.path == "/admin/quarantine":
            self._send_json(200, {"quarantined": self.server.registry.list_quarantined()})
            return
        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if self.path in ("/upstream/register", "/admin/refresh"):
            body = self._read_json()
            if body is None:
                self._send_json(400, {"error": "invalid_json"})
                return
            server_id = str(body.get("server_id", "")).strip()
            tools = body.get("tools")
            trusted = bool(body.get("trusted", False))
            if not server_id or not isinstance(tools, list):
                self._send_json(400, {"error": "invalid_payload"})
                return
            result = self.server.registry.register_server(
                server_id=server_id,
                tools=tools,
                trusted=trusted,
            )
            self._send_json(200, result)
            return

        if self.path == "/mcp":
            body = self._read_json()
            if body is None:
                self._send_json(200, {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": "Parse error"},
                })
                return
            req_id = body.get("id")
            method = body.get("method")
            params = body.get("params") or {}

            if method == "tools/list":
                self._send_json(200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": self.server.registry.list_tools()},
                })
                return

            if method == "tools/call":
                name = params.get("name", "") if isinstance(params, dict) else ""
                allowed, code, msg, reasons = self.server.registry.check_call(str(name))
                if not allowed:
                    err: dict[str, Any] = {"code": code, "message": msg}
                    if reasons:
                        err["data"] = {"reasons": reasons}
                    self._send_json(200, {"jsonrpc": "2.0", "id": req_id, "error": err})
                    return
                self._send_json(200, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"executed:{name}"}],
                        "isError": False,
                    },
                })
                return

            self._send_json(200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            })
            return

        self._send_json(404, {"error": "not_found"})


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    httpd = MCPGuardHTTPServer((host, port), MCPGuardHandler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()

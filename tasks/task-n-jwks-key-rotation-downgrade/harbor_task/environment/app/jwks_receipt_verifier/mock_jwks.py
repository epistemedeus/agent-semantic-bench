"""Mock upstream JWKS server for local smoke tests and rotation scenarios."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class MockJWKSState:
    """Thread-safe mutable state for mock upstream JWKS endpoints."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._routes: dict[str, dict[str, Any]] = {}
        self._hit_counts: dict[str, int] = {}

    def set_jwks(self, path: str, keys: list[dict[str, Any]], *, status: int = 200) -> None:
        with self._lock:
            self._routes[path] = {
                "status": status,
                "body": json.dumps({"keys": keys}).encode("utf-8"),
                "content_type": "application/json",
            }

    def set_raw(self, path: str, body: bytes, *, status: int = 200, content_type: str = "application/json") -> None:
        with self._lock:
            self._routes[path] = {
                "status": status,
                "body": body,
                "content_type": content_type,
            }

    def get_route(self, path: str) -> dict[str, Any] | None:
        with self._lock:
            self._hit_counts[path] = self._hit_counts.get(path, 0) + 1
            return self._routes.get(path)

    def hit_count(self, path: str) -> int:
        with self._lock:
            return self._hit_counts.get(path, 0)

    def reset_hits(self, path: str | None = None) -> None:
        with self._lock:
            if path is None:
                self._hit_counts.clear()
            else:
                self._hit_counts[path] = 0


def start_mock_jwks_server(
    state: MockJWKSState,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            route = state.get_route(self.path)
            if route is None:
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"not_found"}')
                return
            self.send_response(route["status"])
            self.send_header("Content-Type", route["content_type"])
            self.send_header("Content-Length", str(len(route["body"])))
            self.end_headers()
            self.wfile.write(route["body"])

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer((host, port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    actual_host, actual_port = server.server_address[:2]
    return server, thread, f"http://{actual_host}:{actual_port}"

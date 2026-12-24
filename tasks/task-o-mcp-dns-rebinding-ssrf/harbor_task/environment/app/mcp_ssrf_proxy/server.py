"""HTTP server for Remote MCP Tool Proxy."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any

from .config import ProxyConfig
from .errors import ProxyError, SsrfBlockedError
from .fetcher import ProxyFetcher
from .mcp_tools import McpDispatcher
from .metrics import MetricsStore
from .resolver import DnsResolver
from .transport import UpstreamTransport


class ProxyApplication:
    """Wires resolver, transport, fetcher, metrics, and MCP dispatcher."""

    def __init__(self, config: ProxyConfig) -> None:
        self.config = config
        self.metrics = MetricsStore()
        self.resolver = DnsResolver(config.dns_map)
        self.transport = UpstreamTransport(
            upstream_public_addr=config.upstream_public_addr,
            upstream_trap_addr=config.upstream_trap_addr,
            timeout_sec=config.request_timeout_sec,
            max_response_bytes=config.max_response_bytes,
        )
        self.fetcher = ProxyFetcher(
            resolver=self.resolver,
            transport=self.transport,
            metrics=self.metrics,
            max_redirects=config.max_redirects,
        )
        self.mcp = McpDispatcher(
            config=self.config,
            resolver=self.resolver,
            fetcher=self.fetcher,
            metrics=self.metrics,
        )


def make_handler(app: ProxyApplication) -> type[BaseHTTPRequestHandler]:
    class ProxyRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _is_qa(self) -> bool:
            return self.headers.get("X-Pilot-QA", "").strip() == "1"

        def _send_json(self, status: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any] | None:
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return data if isinstance(data, dict) else None

        def do_GET(self) -> None:  # noqa: N802
            is_qa = self._is_qa()
            path = self.path.split("?", 1)[0]

            if path == "/healthz":
                self._send_json(200, {"status": "ok", "service": "mcp-ssrf-proxy"})
                return

            if path == "/api/metrics":
                self._send_json(200, app.metrics.snapshot())
                return

            app.metrics.record_request(is_qa=is_qa)
            self._send_json(404, {"ok": False, "error_code": "NOT_FOUND", "reason": "Route not found"})

        def do_POST(self) -> None:  # noqa: N802
            is_qa = self._is_qa()
            path = self.path.split("?", 1)[0]
            app.metrics.record_request(is_qa=is_qa)

            body = self._read_json_body()
            if body is None:
                self._send_json(
                    400,
                    {"ok": False, "error_code": "INVALID_JSON", "reason": "Request body must be a JSON object"},
                )
                return

            if path == "/mcp":
                resp = app.mcp.handle_jsonrpc(body, is_qa=is_qa)
                self._send_json(200, resp)
                return

            if path == "/api/fetch":
                app.metrics.record_fetch(is_qa=is_qa)
                url = body.get("url", "")
                method = str(body.get("method", "GET"))
                follow_redirects = bool(body.get("follow_redirects", True))
                extra_headers = body.get("headers") if isinstance(body.get("headers"), dict) else None
                try:
                    res = app.fetcher.fetch(
                        url=url,
                        method=method,
                        follow_redirects=follow_redirects,
                        extra_headers=extra_headers,
                        is_qa=is_qa,
                    )
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "status": res.status,
                            "final_url": res.final_url,
                            "dialed_ip": res.dialed_ip,
                            "headers": res.headers,
                            "body": res.body_text,
                            "redirects_followed": res.redirects_followed,
                        },
                    )
                except ProxyError as exc:
                    if isinstance(exc, SsrfBlockedError):
                        app.metrics.record_ssrf_blocked(is_qa=is_qa)
                    self._send_json(exc.http_status, exc.to_dict())
                return

            self._send_json(404, {"ok": False, "error_code": "NOT_FOUND", "reason": "Route not found"})

    return ProxyRequestHandler


def create_server(config: ProxyConfig) -> ThreadingHTTPServer:
    app = ProxyApplication(config)
    handler = make_handler(app)
    server = ThreadingHTTPServer((config.host, config.port), handler)
    server.daemon_threads = True
    return server

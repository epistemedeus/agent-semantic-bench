"""Threaded HTTP server for x402 v1/v2 Bazaar merchant and facilitator."""

from __future__ import annotations

import json
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .bazaar import ROUTE_PRICING
from .facilitator import FacilitatorService
from .metrics import MetricsStore
from .middleware import X402Middleware


class X402ServerState:
    def __init__(self) -> None:
        self.facilitator = FacilitatorService()
        self.middleware = X402Middleware(self.facilitator)
        self.metrics = MetricsStore()


def make_handler(state: X402ServerState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, body: dict[str, Any], extra_headers: dict[str, str] | None = None) -> None:
            payload = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _headers_dict(self) -> dict[str, str]:
            return {k: v for k, v in self.headers.items()}

        def _resource_url(self, path: str) -> str:
            host = self.headers.get("Host", "127.0.0.1")
            return f"http://{host}{path}"

        def do_GET(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            req_headers = self._headers_dict()

            if path == "/health":
                self._send_json(200, {"status": "ok"})
                return

            if path == "/api/metrics":
                self._send_json(200, state.metrics.snapshot())
                return

            if path == "/api/v2/report":
                status, extra_headers, result = state.middleware.enforce(
                    route="/api/v2/report",
                    resource_url=self._resource_url(path),
                    headers=req_headers,
                )
                state.metrics.record(path, status, req_headers)
                if status != 200:
                    self._send_json(status, result, extra_headers)
                    return
                query = urllib.parse.parse_qs(parsed.query)
                report_id = query.get("report_id", ["rep_2026_01"])[0]
                self._send_json(
                    200,
                    {
                        "report_id": report_id,
                        "ready": True,
                        "score": 100,
                        "settlement": result,
                    },
                    extra_headers,
                )
                return

            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            req_headers = self._headers_dict()

            if path == "/api/v2/audit":
                try:
                    req_body = self._read_json_body()
                except Exception:
                    req_body = {}
                status, extra_headers, result = state.middleware.enforce(
                    route="/api/v2/audit",
                    resource_url=self._resource_url(path),
                    headers=req_headers,
                )
                state.metrics.record(path, status, req_headers)
                if status != 200:
                    self._send_json(status, result, extra_headers)
                    return
                target_url = str(req_body.get("target_url", "https://example.com/mcp"))
                self._send_json(
                    200,
                    {
                        "audit_id": "aud_001",
                        "target_url": target_url,
                        "status": "verified",
                        "findings": 0,
                        "settlement": result,
                    },
                    extra_headers,
                )
                return

            if path == "/facilitator/verify":
                try:
                    req_body = self._read_json_body()
                except Exception:
                    self._send_json(400, {"isValid": False, "invalidReason": "invalid_json"})
                    return
                payment_payload = req_body.get("paymentPayload", {})
                requirements = req_body.get("paymentRequirements", {})
                required_amount = int(
                    requirements.get("amount")
                    or requirements.get("maxAmountRequired")
                    or ROUTE_PRICING["/api/v2/audit"]["amount_atomic"]
                )
                res = state.facilitator.verify_payload(
                    payment_payload,
                    required_amount_atomic=required_amount,
                )
                self._send_json(200, res)
                return

            if path == "/facilitator/settle":
                try:
                    req_body = self._read_json_body()
                except Exception:
                    self._send_json(400, {"success": False, "errorReason": "invalid_json"})
                    return
                payment_payload = req_body.get("paymentPayload", {})
                requirements = req_body.get("paymentRequirements", {})
                required_amount = int(
                    requirements.get("amount")
                    or requirements.get("maxAmountRequired")
                    or ROUTE_PRICING["/api/v2/audit"]["amount_atomic"]
                )
                res = state.facilitator.settle_payload(
                    payment_payload,
                    required_amount_atomic=required_amount,
                )
                status = 200 if res.get("success") else 402
                self._send_json(status, res)
                return

            self._send_json(404, {"error": "not_found"})

    return Handler


def create_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    state = X402ServerState()
    return ThreadingHTTPServer((host, port), make_handler(state))

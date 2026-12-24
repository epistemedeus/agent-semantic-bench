"""Threaded HTTP 402 payment-verification server."""

from __future__ import annotations

import hmac
import json
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .pricing import PricingRegistry
from .receipts import ReceiptVerifier, decode_receipt_header
from .resources import normalize_resource, route_key


@dataclass(frozen=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8000
    payee: str = "0x71C7656EC7ab88b098defB751B7401B5f6d8976F"
    facilitator_secret: str = "dev-facilitator-secret"
    quote_secret: str = "dev-quote-secret"
    admin_token: str = "dev-admin-token"
    quote_ttl_sec: int = 300


ENDPOINT_PAYLOADS: dict[str, dict[str, Any]] = {
    "/api/v1/quote-feed": {
        "endpoint": "/api/v1/quote-feed",
        "feed": "usdc-spot-v1",
        "price_usd": "1.0000",
    },
    "/api/v1/report": {
        "endpoint": "/api/v1/report",
        "report_id": "rpt-2026-q4",
        "summary": "synthetic-liquidity-depth-report",
    },
    "/api/v1/batch-score": {
        "endpoint": "/api/v1/batch-score",
        "batch_id": "batch-9001",
        "scores": [0.91, 0.87, 0.94],
    },
}


class X402HTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.pricing = PricingRegistry(
            quote_secret=config.quote_secret,
            payee=config.payee,
            quote_ttl_sec=config.quote_ttl_sec,
        )
        self.verifier = ReceiptVerifier(
            pricing=self.pricing,
            facilitator_secret=config.facilitator_secret,
            payee=config.payee,
        )
        super().__init__((config.host, config.port), X402RequestHandler)


class X402RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("body must be a JSON object")
        return parsed

    def do_GET(self) -> None:
        server: X402HTTPServer = self.server  # type: ignore[assignment]
        try:
            resource = normalize_resource(self.path)
            dispatch_path = route_key(self.path)
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_path", "detail": str(exc)})
            return

        if dispatch_path == "/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "payee": server.config.payee,
                    "asset": "USDC",
                    "decimals": 6,
                },
            )
            return

        if dispatch_path not in ENDPOINT_PAYLOADS:
            self._send_json(404, {"error": "not_found"})
            return

        receipt_hdr = self.headers.get("X-Payment-Receipt")
        if not receipt_hdr:
            quote = server.pricing.issue_quote(resource)
            self._send_json(
                402,
                {"error": "payment_required", "quote": quote},
                extra_headers={"X-Payment-Required": "x402"},
            )
            return

        try:
            receipt = decode_receipt_header(receipt_hdr)
        except Exception as exc:
            self._send_json(400, {"error": "malformed_receipt", "detail": str(exc)})
            return

        result = server.verifier.verify_and_consume(resource, receipt)
        if not result.ok:
            extra = {"X-Payment-Required": "x402"} if result.status_code == 402 else None
            self._send_json(
                result.status_code,
                {"error": result.error or "payment_rejected"},
                extra_headers=extra,
            )
            return

        payload = dict(ENDPOINT_PAYLOADS[dispatch_path])
        payload["paid_atomic"] = result.amount_atomic
        payload["tx_hash"] = result.tx_hash
        self._send_json(200, payload)

    def do_POST(self) -> None:
        server: X402HTTPServer = self.server  # type: ignore[assignment]
        try:
            dispatch_path = route_key(self.path)
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_path", "detail": str(exc)})
            return

        if dispatch_path != "/admin/price":
            self._send_json(404, {"error": "not_found"})
            return

        auth = self.headers.get("Authorization", "")
        expected_auth = f"Bearer {server.config.admin_token}"
        if not hmac.compare_digest(auth, expected_auth):
            self._send_json(401, {"error": "unauthorized"})
            return

        try:
            body = self._read_json_body()
            target_resource = normalize_resource(str(body["resource"]))
            entry = server.pricing.update_price(target_resource, body["price_atomic"])
        except KeyError as exc:
            self._send_json(404, {"error": "unknown_resource", "detail": str(exc)})
            return
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": "invalid_price_update", "detail": str(exc)})
            return

        self._send_json(
            200,
            {
                "resource": entry.resource,
                "price_atomic": entry.price_atomic,
                "price_version": entry.price_version,
            },
        )


def create_server(config: ServerConfig) -> X402HTTPServer:
    return X402HTTPServer(config)

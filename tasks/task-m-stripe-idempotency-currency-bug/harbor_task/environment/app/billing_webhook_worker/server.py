"""Threaded HTTP server for the multi-currency billing webhook worker."""

from __future__ import annotations

import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from .currencies import (
    BASE_USDC_CONTRACT,
    BASE_USDC_NETWORK_V1,
    BASE_USDC_NETWORK_V2,
    BASE_USDC_TREASURY_PAY_TO,
    CURRENCY_SPECS,
    STRIPE_USD_FALLBACK_AMOUNT,
    STRIPE_USD_FALLBACK_BUY_URL,
)
from .db import BillingStore
from .metrics import MetricsTracker
from .processor import WebhookProcessor
from .signature import verify_webhook_signature


def build_x402_payment_required_payload() -> dict[str, Any]:
    """Build x402 v2 PAYMENT-REQUIRED metadata with Bazaar extensions."""
    return {
        "x402Version": 2,
        "accepts": [
            {
                "scheme": "exact",
                "network": BASE_USDC_NETWORK_V2,
                "asset": BASE_USDC_CONTRACT,
                "payTo": BASE_USDC_TREASURY_PAY_TO,
                "amount": "1000000",
                "maxTimeoutSeconds": 60,
            }
        ],
        "extensions": {
            "bazaar": {
                "info": {
                    "input": {
                        "type": "http",
                        "method": "GET",
                        "path": "/api/paid-report",
                    },
                    "output": {
                        "type": "json",
                        "description": "Multi-currency billing audit summary",
                    },
                },
                "schema": {
                    "type": "object",
                    "properties": {
                        "report_id": {"type": "string"},
                        "currencies": {"type": "array"},
                    },
                    "required": ["report_id", "currencies"],
                },
            }
        },
    }


def build_402_body() -> dict[str, Any]:
    """Build HTTP 402 body with x402 v1 outputSchema.input and separate Stripe USD fallback."""
    return {
        "error": "PAYMENT_REQUIRED",
        "x402Version": 1,
        "accepts": [
            {
                "scheme": "exact",
                "network": BASE_USDC_NETWORK_V1,
                "asset": BASE_USDC_CONTRACT,
                "payTo": BASE_USDC_TREASURY_PAY_TO,
                "maxAmountRequired": "1000000",
                "outputSchema": {
                    "input": {
                        "type": "http",
                        "method": "GET",
                        "discoverable": True,
                    }
                },
            }
        ],
        "stripe_usd_fallback": {
            "currency": "USD",
            "amount_usd": STRIPE_USD_FALLBACK_AMOUNT,
            "buy_url": STRIPE_USD_FALLBACK_BUY_URL,
        },
    }


class BillingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        db_path: str,
        webhook_secret: str = "whsec_test_secret",
    ) -> None:
        self.store = BillingStore(db_path)
        self.processor = WebhookProcessor(self.store)
        self.metrics = MetricsTracker()
        self.webhook_secret = webhook_secret
        super().__init__(server_address, BillingRequestHandler)


class BillingRequestHandler(BaseHTTPRequestHandler):
    server: BillingHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _is_qa_request(self) -> bool:
        val = self.headers.get("X-Pilot-QA", "")
        return val.strip() == "1"

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        is_qa = self._is_qa_request()
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/healthz":
            self._send_json(200, {"status": "ok"})
            return

        if path == "/api/metrics":
            self._send_json(200, self.server.metrics.snapshot())
            return

        self.server.metrics.record_request(is_qa=is_qa)

        if path == "/api/billing/info":
            self._send_json(
                200,
                {
                    "currencies": CURRENCY_SPECS,
                    "usdc_rail": {
                        "network_v2": BASE_USDC_NETWORK_V2,
                        "network_v1": BASE_USDC_NETWORK_V1,
                        "contract": BASE_USDC_CONTRACT,
                        "pay_to": BASE_USDC_TREASURY_PAY_TO,
                        "decimals": 6,
                    },
                    "stripe_usd_fallback": {
                        "currency": "USD",
                        "amount_usd": STRIPE_USD_FALLBACK_AMOUNT,
                        "buy_url": STRIPE_USD_FALLBACK_BUY_URL,
                    },
                },
            )
            return

        if path == "/api/paid-report":
            pr_json = json.dumps(
                build_x402_payment_required_payload(), separators=(",", ":")
            ).encode("utf-8")
            pr_b64 = base64.b64encode(pr_json).decode("ascii")
            self._send_json(
                402,
                build_402_body(),
                extra_headers={"PAYMENT-REQUIRED": pr_b64},
            )
            return

        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "accounts" and parts[3] == "balances":
            account_id = parts[2]
            self._send_json(200, self.server.store.get_account_balances(account_id))
            return

        self._send_json(404, {"error": "NOT_FOUND"})

    def do_POST(self) -> None:
        is_qa = self._is_qa_request()
        parsed = urlparse(self.path)
        path = parsed.path
        self.server.metrics.record_request(is_qa=is_qa)

        if path != "/webhooks/billing":
            self._send_json(404, {"error": "NOT_FOUND"})
            return

        length_str = self.headers.get("Content-Length", "0")
        try:
            length = int(length_str)
        except ValueError:
            self.server.metrics.record_webhook("rejected", is_qa=is_qa)
            self._send_json(400, {"error": "INVALID_CONTENT_LENGTH"})
            return

        raw_body = self.rfile.read(length) if length > 0 else b""
        sig_header = self.headers.get("X-Webhook-Signature")
        sig_ok, sig_err = verify_webhook_signature(
            self.server.webhook_secret,
            sig_header,
            raw_body,
        )
        if not sig_ok:
            self.server.metrics.record_webhook("rejected", is_qa=is_qa)
            self._send_json(401, {"error": sig_err or "INVALID_SIGNATURE"})
            return

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.server.metrics.record_webhook("rejected", is_qa=is_qa)
            self._send_json(400, {"error": "INVALID_JSON"})
            return

        if not isinstance(payload, dict):
            self.server.metrics.record_webhook("rejected", is_qa=is_qa)
            self._send_json(400, {"error": "INVALID_JSON_OBJECT"})
            return

        idem_key = self.headers.get("Idempotency-Key")
        status, resp, outcome = self.server.processor.process_event(
            payload, idempotency_key=idem_key
        )
        self.server.metrics.record_webhook(outcome, is_qa=is_qa)
        self._send_json(status, resp)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: str = "billing.db",
    webhook_secret: str = "whsec_test_secret",
) -> BillingHTTPServer:
    return BillingHTTPServer((host, port), db_path=db_path, webhook_secret=webhook_secret)

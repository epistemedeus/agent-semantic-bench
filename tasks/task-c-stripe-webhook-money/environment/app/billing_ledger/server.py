"""HTTP server exposing webhook ingestion and ledger queries."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any
from urllib.parse import unquote, urlsplit

from .ledger import BillingLedger, LedgerError
from .signatures import SignatureError, verify_webhook_signature


class BillingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        webhook_secret: str,
        tolerance_seconds: int = 300,
        audit_delay_sec: float = 0.015,
    ) -> None:
        super().__init__(server_address, BillingRequestHandler)
        self.webhook_secret = webhook_secret
        self.tolerance_seconds = tolerance_seconds
        self.ledger = BillingLedger(audit_delay_sec=audit_delay_sec)


class BillingRequestHandler(BaseHTTPRequestHandler):
    server: BillingHTTPServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, body: dict[str, Any]) -> None:
        encoded = json.dumps(body, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/health":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        parts = [p for p in path.split("/") if p]
        if len(parts) == 3 and parts[0] == "accounts" and parts[2] == "balance":
            merchant_id = unquote(parts[1])
            self._send_json(HTTPStatus.OK, self.server.ledger.get_merchant_balances(merchant_id))
            return

        if len(parts) == 2 and parts[0] == "charges":
            charge_id = unquote(parts[1])
            try:
                self._send_json(HTTPStatus.OK, self.server.ledger.get_charge(charge_id))
            except LedgerError as exc:
                self._send_json(exc.status_code, {"error": exc.code, "message": exc.message})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path != "/webhooks/billing":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return

        content_length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(content_length)
        sig_header = self.headers.get("Billing-Signature")

        try:
            verify_webhook_signature(
                raw_body=raw_body,
                header_value=sig_header,
                secret=self.server.webhook_secret,
                tolerance_seconds=self.server.tolerance_seconds,
            )
        except SignatureError as exc:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "invalid_signature", "message": str(exc)})
            return

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"})
            return

        try:
            result = self.server.ledger.process_event(payload)
        except LedgerError as exc:
            self._send_json(exc.status_code, {"error": exc.code, "message": exc.message})
            return

        self._send_json(HTTPStatus.OK, result)

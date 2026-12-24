"""HTTP server exposing the multi-rail settlement API."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .assets import rail_metadata
from .db import init_db
from .metrics import MetricsRegistry
from .settlement import SettlementError, SettlementService


class SettlementHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], db_path: str | Path) -> None:
        init_db(db_path)
        self.service = SettlementService(db_path)
        self.metrics = MetricsRegistry()
        super().__init__(server_address, SettlementHandler)


class SettlementHandler(BaseHTTPRequestHandler):
    server: SettlementHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _is_qa(self) -> bool:
        return (self.headers.get("X-Pilot-QA") or "").strip() == "1"

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SettlementError("INVALID_JSON", "Malformed JSON request body", 400) from exc
        if not isinstance(data, dict):
            raise SettlementError("INVALID_JSON", "JSON body must be an object", 400)
        return data

    def _idempotency_key(self, payload: dict[str, Any]) -> str | None:
        hdr = self.headers.get("Idempotency-Key")
        if hdr is not None and hdr.strip():
            return hdr.strip()
        body_key = payload.get("idempotency_key")
        if isinstance(body_key, str) and body_key.strip():
            return body_key.strip()
        return None

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        is_qa = self._is_qa()

        if path == "/health":
            self._send_json(200, {"status": "ok", "rails": rail_metadata()})
            return

        if path == "/api/metrics":
            self._send_json(200, self.server.metrics.snapshot())
            return

        if path.startswith("/v1/accounts/") and path.endswith("/balances"):
            self.server.metrics.record_request(is_qa=is_qa)
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "v1" and parts[1] == "accounts" and parts[3] == "balances":
                account_id = parts[2]
                self._send_json(200, self.server.service.get_account_balances(account_id))
                return

        self.server.metrics.record_error(is_qa=is_qa)
        self._send_json(404, {"error": {"code": "NOT_FOUND", "message": f"Unknown path: {path}"}})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        is_qa = self._is_qa()
        self.server.metrics.record_request(is_qa=is_qa)

        try:
            payload = self._read_json()
            idem_key = self._idempotency_key(payload)

            if path == "/v1/deposits":
                status, body = self.server.service.create_deposit(payload, idempotency_key=idem_key)
                self._send_json(status, body)
                return

            if path == "/v1/settlements":
                status, body = self.server.service.create_settlement(payload, idempotency_key=idem_key)
                if status == 200 and not body.get("replayed"):
                    self.server.metrics.record_settlement(is_qa=is_qa)
                self._send_json(status, body)
                return

            if path == "/v1/payouts":
                status, body = self.server.service.create_payout(payload, idempotency_key=idem_key)
                if status == 200 and not body.get("replayed"):
                    self.server.metrics.record_payout(is_qa=is_qa)
                self._send_json(status, body)
                return

            if path == "/v1/settlements/batch":
                status, body = self.server.service.create_batch_settlement(payload, idempotency_key=idem_key)
                if status == 200 and not body.get("replayed"):
                    self.server.metrics.record_batch(is_qa=is_qa)
                self._send_json(status, body)
                return

            self.server.metrics.record_error(is_qa=is_qa)
            self._send_json(404, {"error": {"code": "NOT_FOUND", "message": f"Unknown path: {path}"}})
        except SettlementError as exc:
            self.server.metrics.record_error(is_qa=is_qa)
            self._send_json(exc.status_code, exc.to_body())
        except Exception as exc:  # noqa: BLE001
            self.server.metrics.record_error(is_qa=is_qa)
            self._send_json(500, {"error": {"code": "INTERNAL_ERROR", "message": str(exc)}})

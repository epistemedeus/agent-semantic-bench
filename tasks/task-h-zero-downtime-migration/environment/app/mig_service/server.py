"""Threaded HTTP API for the zero-downtime migration service."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from urllib.parse import unquote, urlparse

from .backfill import run_backfill
from .db import init_db
from .dual_write import (
    ServiceError,
    create_account,
    delete_account,
    get_account,
    list_accounts,
    transfer_funds,
    update_account,
)
from .migrations import expand_schema, get_migration_status, get_phase, verify_consistency
from .rollback import cutover_to_v2, rollback_to_v1


class MigrationHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], db_path: str) -> None:
        self.db_path = db_path
        init_db(db_path)
        super().__init__(server_address, MigrationRequestHandler)


class MigrationRequestHandler(BaseHTTPRequestHandler):
    server: MigrationHTTPServer

    def log_message(self, format: str, *args: object) -> None:  # noqa: A003
        return

    def _send_json(self, status: int, payload: dict | list) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return {}
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ServiceError(400, "invalid Content-Length") from exc
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ServiceError(400, f"invalid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ServiceError(400, "JSON body must be an object")
        return parsed

    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        db_path = self.server.db_path
        try:
            if method == "GET" and path == "/health":
                self._send_json(HTTPStatus.OK, {"status": "ok", "phase": get_phase(db_path)})
                return

            if method == "GET" and path == "/migrate/status":
                self._send_json(HTTPStatus.OK, get_migration_status(db_path))
                return

            if method == "GET" and path == "/migrate/verify":
                self._send_json(HTTPStatus.OK, verify_consistency(db_path))
                return

            if method == "POST" and path == "/migrate/expand":
                self._send_json(HTTPStatus.OK, expand_schema(db_path))
                return

            if method == "POST" and path == "/migrate/backfill":
                body = self._read_json_body()
                batch_size = body.get("batch_size", 20)
                batch_delay_ms = body.get("batch_delay_ms", 0)
                self._send_json(
                    HTTPStatus.OK,
                    run_backfill(db_path, batch_size=batch_size, batch_delay_ms=batch_delay_ms),
                )
                return

            if method == "POST" and path == "/migrate/cutover":
                self._send_json(HTTPStatus.OK, cutover_to_v2(db_path))
                return

            if method == "POST" and path == "/migrate/rollback":
                self._send_json(HTTPStatus.OK, rollback_to_v1(db_path))
                return

            if method == "POST" and path == "/accounts/transfer":
                body = self._read_json_body()
                if "from_id" not in body or "to_id" not in body or "amount_cents" not in body:
                    raise ServiceError(400, "from_id, to_id, and amount_cents are required")
                res = transfer_funds(
                    db_path,
                    from_id=str(body["from_id"]),
                    to_id=str(body["to_id"]),
                    amount_cents=body["amount_cents"],
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if method == "GET" and path == "/accounts":
                self._send_json(HTTPStatus.OK, {"accounts": list_accounts(db_path)})
                return

            if method == "POST" and path == "/accounts":
                body = self._read_json_body()
                if "email" not in body or "balance_cents" not in body:
                    raise ServiceError(400, "email and balance_cents are required")
                acc = create_account(
                    db_path,
                    email=body["email"],
                    balance_cents=body["balance_cents"],
                    status=body.get("status", "active"),
                    account_id=body.get("id"),
                )
                self._send_json(HTTPStatus.CREATED, acc)
                return

            if path.startswith("/accounts/"):
                acc_id = unquote(path[len("/accounts/") :])
                if "/" in acc_id or not acc_id:
                    raise ServiceError(404, "not found")
                if method == "GET":
                    self._send_json(HTTPStatus.OK, get_account(db_path, acc_id))
                    return
                if method == "PATCH":
                    body = self._read_json_body()
                    acc = update_account(
                        db_path,
                        account_id=acc_id,
                        email=body.get("email"),
                        balance_cents=body.get("balance_cents"),
                        status=body.get("status"),
                    )
                    self._send_json(HTTPStatus.OK, acc)
                    return
                if method == "DELETE":
                    self._send_json(HTTPStatus.OK, delete_account(db_path, acc_id))
                    return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except ServiceError as exc:
            self._send_json(exc.status_code, {"error": exc.message})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def do_DELETE(self) -> None:
        self._handle("DELETE")


def create_server(host: str, port: int, db_path: str) -> MigrationHTTPServer:
    return MigrationHTTPServer((host, port), db_path)


def run_server(host: str = "127.0.0.1", port: int = 8000, db_path: str | None = None) -> None:
    resolved_db = db_path or os.environ.get("MIG_DB_PATH", "/tmp/mig_service.db")
    srv = create_server(host, port, resolved_db)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()

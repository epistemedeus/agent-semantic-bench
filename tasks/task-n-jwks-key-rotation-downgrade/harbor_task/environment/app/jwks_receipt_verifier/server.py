"""HTTP server for the Ed25519 JWKS receipt verification service."""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .jwks_cache import JWKSCache
from .metrics import MetricsCollector
from .verifier import ReceiptVerifier


def build_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    issuer_jwks_map: dict[str, str] | None = None,
    expected_audience: str = "https://receipts.samedaydesk.example",
    cache_ttl_sec: float = 300.0,
    refresh_cooldown_sec: float = 0.5,
    clock_skew_sec: float = 30.0,
) -> ThreadingHTTPServer:
    metrics = MetricsCollector()
    jwks_cache = JWKSCache(
        issuer_jwks_map or {},
        cache_ttl_sec=cache_ttl_sec,
        refresh_cooldown_sec=refresh_cooldown_sec,
        metrics=metrics,
    )
    verifier = ReceiptVerifier(
        jwks_cache,
        expected_audience=expected_audience,
        clock_skew_sec=clock_skew_sec,
    )

    class RequestHandler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/healthz":
                self._send_json(200, {"status": "ok"})
                return
            if path == "/api/metrics":
                self._send_json(200, metrics.snapshot())
                return
            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path != "/api/verify-receipt":
                self._send_json(404, {"error": "not_found"})
                return

            metrics.record_request(self.headers)
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                metrics.record_verify(False, self.headers)
                self._send_json(400, {"valid": False, "error": "invalid_content_length"})
                return

            raw = self.rfile.read(max(0, min(length, 1024 * 1024)))
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                metrics.record_verify(False, self.headers)
                self._send_json(400, {"valid": False, "error": "invalid_json"})
                return

            if not isinstance(body, dict) or not isinstance(body.get("receipt"), str):
                metrics.record_verify(False, self.headers)
                self._send_json(400, {"valid": False, "error": "missing_receipt"})
                return

            result = verifier.verify_receipt(body["receipt"])
            metrics.record_verify(result.valid, self.headers)
            if result.valid:
                self._send_json(
                    200,
                    {
                        "valid": True,
                        "issuer": result.issuer,
                        "kid": result.kid,
                        "receipt_id": result.receipt_id,
                        "claims": result.claims,
                    },
                )
            else:
                self._send_json(
                    401,
                    {
                        "valid": False,
                        "error": result.error or "verification_failed",
                        "detail": result.detail or "",
                    },
                )

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer((host, port), RequestHandler)
    return server


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    raw_map = os.environ.get("JWKS_ISSUER_MAP_JSON", "{}")
    issuer_map = json.loads(raw_map)
    expected_audience = os.environ.get("EXPECTED_AUDIENCE", "https://receipts.samedaydesk.example")
    cache_ttl_sec = float(os.environ.get("JWKS_CACHE_TTL_SEC", "300"))
    refresh_cooldown_sec = float(os.environ.get("JWKS_REFRESH_COOLDOWN_SEC", "0.5"))
    clock_skew_sec = float(os.environ.get("CLOCK_SKEW_SEC", "30"))

    server = build_server(
        host=host,
        port=port,
        issuer_jwks_map=issuer_map,
        expected_audience=expected_audience,
        cache_ttl_sec=cache_ttl_sec,
        refresh_cooldown_sec=refresh_cooldown_sec,
        clock_skew_sec=clock_skew_sec,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

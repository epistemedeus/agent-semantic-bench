"""Pure asyncio HTTP/1.1 server for the x402 split-brain gateway."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import sqlite3
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

from .assets import (
    AssetValidationError,
    canonicalize_address,
    canonicalize_chain,
    parse_amount_atomic,
    validate_payment_target,
)
from .bazaar import build_payment_required_response
from .config import PAID_ROUTES, GatewayConfig, PaidRouteSpec
from .crypto import SignatureError, verify_authorization_signature
from .facilitator import AsyncFacilitator
from .ledger import LedgerStore
from .metrics import MetricsTracker
from .nonces import NonceReplayError, NonceStore
from .retry_coord import RetryCoordinator


class SplitBrainGatewayApp:
    def __init__(self, config: GatewayConfig) -> None:
        self.config = config
        self.conn = sqlite3.connect(config.db_path, check_same_thread=False)
        self.facilitator = AsyncFacilitator(self.conn)
        self.ledger = LedgerStore(self.conn)
        self.nonces = NonceStore(self.conn)
        self.coordinator = RetryCoordinator(
            facilitator=self.facilitator,
            ledger=self.ledger,
            nonces=self.nonces,
        )
        self.metrics = MetricsTracker()

    def close(self) -> None:
        self.conn.close()

    def _parse_payment_header(self, headers: dict[str, str]) -> dict[str, Any] | None:
        raw = headers.get("payment-signature") or headers.get("x-payment")
        if not raw:
            return None
        try:
            decoded = base64.b64decode(raw.encode("ascii"), validate=True).decode("utf-8")
            obj = json.loads(decoded)
            if not isinstance(obj, dict):
                raise ValueError("Payment payload must be a JSON object")
            return obj
        except Exception as exc:
            raise ValueError(f"Malformed payment header: {exc}") from exc

    async def handle_request(
        self,
        method: str,
        raw_path: str,
        headers: dict[str, str],
        body_bytes: bytes,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        path = urlsplit(raw_path).path

        if method == "GET" and path == "/healthz":
            return 200, {"Content-Type": "application/json"}, {
                "status": "ok",
                "service": "x402-splitbrain",
            }

        if method == "GET" and path == "/api/metrics":
            return 200, {"Content-Type": "application/json"}, self.metrics.snapshot()

        if method == "GET" and path == "/api/v1/ledger/balances":
            status, resp_headers, body = (
                200,
                {"Content-Type": "application/json"},
                self.ledger.get_balances(),
            )
            self.metrics.record_request(headers, path, status)
            return status, resp_headers, body

        if method == "GET" and path == "/api/v1/facilitator/stats":
            return 200, {"Content-Type": "application/json"}, self.facilitator.stats()

        if method == "POST" and path == "/api/v1/reconcile":
            summary = await self.coordinator.reconcile_pending()
            self.metrics.record_request(headers, path, 200)
            return 200, {"Content-Type": "application/json"}, summary

        if method == "POST" and path == "/api/v1/stripe/credit":
            status, resp_headers, body = self._handle_stripe_credit(headers, body_bytes)
            self.metrics.record_request(headers, path, status)
            return status, resp_headers, body

        route = PAID_ROUTES.get(path)
        if route is not None and method == route.method:
            status, resp_headers, body = await self._handle_paid_route(route, headers, body_bytes)
            self.metrics.record_request(headers, path, status)
            return status, resp_headers, body

        self.metrics.record_request(headers, path, 404)
        return 404, {"Content-Type": "application/json"}, {
            "error": "NOT_FOUND",
            "message": f"Unknown route: {method} {path}",
        }

    def _handle_stripe_credit(
        self, headers: dict[str, str], body_bytes: bytes
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        try:
            payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
        except Exception:
            return 400, {"Content-Type": "application/json"}, {
                "error": "INVALID_JSON",
                "message": "Request body must be valid JSON",
            }

        idem_key = (headers.get("idempotency-key") or payload.get("event_id") or "").strip()
        if not idem_key:
            return 400, {"Content-Type": "application/json"}, {
                "error": "MISSING_IDEMPOTENCY_KEY",
                "message": "Stripe credit requires Idempotency-Key or event_id",
            }

        try:
            if "amount_usd" in payload:
                amount_cents = parse_amount_atomic(payload["amount_usd"], decimals=2, is_decimal_display=True)
            else:
                amount_cents = parse_amount_atomic(payload.get("amount_cents"), decimals=2, is_decimal_display=False)
        except AssetValidationError as exc:
            return exc.status_code, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }

        tx_hash = f"stripe_{hashlib.sha256(idem_key.encode('utf-8')).hexdigest()[:16]}"
        self.ledger.credit(
            idempotency_key=idem_key,
            rail_key="stripe:USD",
            amount_atomic=amount_cents,
            decimals=2,
            tx_hash=tx_hash,
        )
        return 200, {"Content-Type": "application/json"}, {
            "status": "credited",
            "rail": "stripe:USD",
            "amount_cents": amount_cents,
            "tx_hash": tx_hash,
        }

    async def _handle_paid_route(
        self,
        route: PaidRouteSpec,
        headers: dict[str, str],
        body_bytes: bytes,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        try:
            req_body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
            if not isinstance(req_body, dict):
                raise ValueError("Body must be a JSON object")
        except Exception:
            return 400, {"Content-Type": "application/json"}, {
                "error": "INVALID_JSON",
                "message": "Request body must be a JSON object",
            }

        has_payment_header = bool(headers.get("payment-signature") or headers.get("x-payment"))
        if not has_payment_header:
            resp_headers, body = build_payment_required_response(route, is_retry=False)
            return 402, resp_headers, body

        try:
            payment = self._parse_payment_header(headers)
            assert payment is not None
        except ValueError as exc:
            resp_headers, body = build_payment_required_response(
                route,
                error_code="INVALID_PAYMENT_HEADER",
                error_message=str(exc),
                is_retry=True,
            )
            return 402, resp_headers, body

        x402_version = int(payment.get("x402Version", 2))
        raw_chain = str(payment.get("network") or "")
        payload = payment.get("payload") if isinstance(payment.get("payload"), dict) else {}
        auth = payload.get("authorization") if isinstance(payload.get("authorization"), dict) else {}
        signature = str(payload.get("signature") or "")

        raw_payer = str(auth.get("from") or "")
        raw_pay_to = str(auth.get("to") or "")
        raw_asset = str(auth.get("asset") or payment.get("asset") or "")
        raw_nonce = str(auth.get("nonce") or "").strip()
        raw_amount = auth.get("value")
        try:
            valid_before = int(auth.get("validBefore", 0))
        except Exception:
            valid_before = 0

        try:
            chain = canonicalize_chain(raw_chain)
            asset = validate_payment_target(chain, raw_asset, raw_pay_to)
            payer = canonicalize_address(asset.canonical_chain, raw_payer)
            pay_to = canonicalize_address(asset.canonical_chain, raw_pay_to)
            amount_atomic = parse_amount_atomic(raw_amount, decimals=asset.decimals)
        except AssetValidationError as exc:
            return exc.status_code, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }

        required_atomic = (
            route.base_usdc_atomic
            if "8453" in asset.rail_key
            else route.solana_usdc_atomic
        )
        if amount_atomic < required_atomic:
            resp_headers, body = build_payment_required_response(
                route,
                error_code="INSUFFICIENT_PAYMENT",
                error_message=f"Required {required_atomic} atomic units, got {amount_atomic}",
                is_retry=True,
            )
            return 402, resp_headers, body

        if not raw_nonce:
            resp_headers, body = build_payment_required_response(
                route,
                error_code="MISSING_NONCE",
                error_message="Authorization nonce is required",
                is_retry=True,
            )
            return 402, resp_headers, body

        try:
            verify_authorization_signature(
                self.config.signing_secret,
                chain=asset.canonical_chain,
                asset_contract=asset.contract,
                pay_to=pay_to,
                payer=payer,
                amount_atomic=amount_atomic,
                nonce=raw_nonce,
                valid_before=valid_before,
                signature=signature,
                x402_version=x402_version,
            )
        except SignatureError as exc:
            resp_headers, body = build_payment_required_response(
                route,
                error_code=exc.code,
                error_message=exc.message,
                is_retry=True,
            )
            return 402, resp_headers, body

        idem_key = (headers.get("idempotency-key") or f"nonce:{asset.canonical_chain}:{payer}:{raw_nonce}").strip()
        body_hash = hashlib.sha256(
            json.dumps(req_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        fingerprint = hashlib.sha256(
            f"{route.method}|{route.path}|{asset.canonical_chain}|{asset.contract}|{pay_to}|{payer}|{amount_atomic}|{body_hash}".encode(
                "utf-8"
            )
        ).hexdigest()

        delay_ms = int(headers.get("x-sim-facilitator-delay-ms", "0") or "0")
        sim_mode = (headers.get("x-sim-facilitator-mode") or "normal").strip()

        def build_resource_response(tx_hash: str, receipt: dict[str, Any]) -> dict[str, Any]:
            if route.path == "/api/v1/audit/scan":
                target = str(req_body.get("target", "unknown"))
                return {
                    "scan_id": f"scan_{hashlib.sha256(idem_key.encode('utf-8')).hexdigest()[:10]}",
                    "target": target,
                    "findings_count": 0,
                    "receipt_tx": tx_hash,
                    "receipt": receipt,
                }
            order_id = str(req_body.get("order_id", "unknown"))
            return {
                "quote_id": f"qt_{hashlib.sha256(idem_key.encode('utf-8')).hexdigest()[:10]}",
                "order_id": order_id,
                "rail": asset.canonical_chain,
                "receipt_tx": tx_hash,
                "receipt": receipt,
            }

        try:
            res = await self.coordinator.execute_payment(
                idempotency_key=idem_key,
                request_fingerprint=fingerprint,
                asset=asset,
                payer=payer,
                pay_to=pay_to,
                amount_atomic=amount_atomic,
                nonce=raw_nonce,
                resource_path=route.path,
                response_payload_builder=build_resource_response,
                delay_ms=delay_ms,
                sim_mode=sim_mode,
            )
        except NonceReplayError as exc:
            return 409, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }

        if res.status_code == 402:
            resp_headers, body = build_payment_required_response(
                route,
                error_code=str(res.body.get("error", "PAYMENT_FAILED")),
                error_message=str(res.body.get("message", "Payment settlement failed")),
                is_retry=True,
            )
            return 402, resp_headers, body

        return res.status_code, res.headers, res.body


async def _handle_client(
    app: SplitBrainGatewayApp,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    try:
        request_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
        if not request_line:
            return
        parts = request_line.decode("latin-1").strip().split(" ")
        if len(parts) < 2:
            return
        method, raw_path = parts[0].upper(), parts[1]

        headers: dict[str, str] = {}
        while True:
            line = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if not line or line in (b"\r\n", b"\n"):
                break
            decoded = line.decode("latin-1").strip()
            if ":" in decoded:
                k, v = decoded.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        content_length = int(headers.get("content-length", "0") or "0")
        body_bytes = b""
        if content_length > 0:
            body_bytes = await asyncio.wait_for(reader.readexactly(content_length), timeout=10.0)

        status, resp_headers, resp_body = await app.handle_request(method, raw_path, headers, body_bytes)
        payload = json.dumps(resp_body, separators=(",", ":")).encode("utf-8")
        try:
            reason = HTTPStatus(status).phrase
        except ValueError:
            reason = "OK"

        head_lines = [f"HTTP/1.1 {status} {reason}"]
        final_headers = dict(resp_headers)
        final_headers.setdefault("Content-Type", "application/json")
        final_headers["Content-Length"] = str(len(payload))
        final_headers["Connection"] = "close"
        for k, v in final_headers.items():
            head_lines.append(f"{k}: {v}")
        raw_response = ("\r\n".join(head_lines) + "\r\n\r\n").encode("latin-1") + payload
        writer.write(raw_response)
        await writer.drain()
    except Exception as exc:
        err = json.dumps({"error": "INTERNAL_ERROR", "message": str(exc)}).encode("utf-8")
        raw = (
            f"HTTP/1.1 500 Internal Server Error\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(err)}\r\nConnection: close\r\n\r\n"
        ).encode("latin-1") + err
        try:
            writer.write(raw)
            await writer.drain()
        except Exception:
            pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def run_server(config: GatewayConfig) -> None:
    app = SplitBrainGatewayApp(config)
    server = await asyncio.start_server(
        lambda r, w: _handle_client(app, r, w),
        host=config.host,
        port=config.port,
    )
    try:
        async with server:
            await server.serve_forever()
    finally:
        app.close()

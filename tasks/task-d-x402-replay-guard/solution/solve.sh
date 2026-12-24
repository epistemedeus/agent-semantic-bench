#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/x402_guard"

cat > "${PKG}/resources.py" <<'PY'
"""Canonical request path normalization and validation for x402_guard."""

from __future__ import annotations

import re

_FORBIDDEN_SEQUENCES = ("%2f", "%5c", "%00", "%2e", "\\", "//")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def normalize_resource(raw_path: str) -> str:
    """Return canonical resource path or raise ValueError for unsafe/malformed targets."""
    if not isinstance(raw_path, str) or not raw_path:
        raise ValueError("path must be a non-empty string")

    # Strip fragment then query string
    path = raw_path.split("#", 1)[0].split("?", 1)[0]
    if not path.startswith("/"):
        raise ValueError("path must start with /")

    if _CONTROL_RE.search(path):
        raise ValueError("path contains control characters")

    lowered = path.lower()
    for seq in _FORBIDDEN_SEQUENCES:
        if seq in lowered:
            raise ValueError(f"forbidden path sequence: {seq}")

    segments = path.split("/")
    for seg in segments:
        if seg in (".", ".."):
            raise ValueError("dot-segments are forbidden")

    if len(path) > 1 and path.endswith("/"):
        path = path[:-1]

    return path


def is_canonical_resource(path: str) -> bool:
    """Return True iff path is already in exact canonical form (no query, no trailing slash)."""
    if not isinstance(path, str) or not path:
        return False
    if "?" in path or "#" in path:
        return False
    try:
        return normalize_resource(path) == path
    except ValueError:
        return False


def route_key(raw_path: str) -> str:
    """Canonical route dispatch key (identical to normalize_resource)."""
    return normalize_resource(raw_path)
PY

cat > "${PKG}/units.py" <<'PY'
"""Strict atomic USDC unit parsing and EVM address validation."""

from __future__ import annotations

import re
from typing import Any

MAX_UINT64 = (1 << 64) - 1
_CANONICAL_UINT_RE = re.compile(r"^[1-9][0-9]*$")
_EVM_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


def parse_atomic_usdc(raw: Any) -> int:
    """Parse strict canonical atomic USDC integer within [1, 2**64 - 1].

    Accepts:
      - Exact Python int (excluding bool) in [1, MAX_UINT64]
      - Canonical base-10 digit string matching ^[1-9][0-9]*$ in [1, MAX_UINT64]
    Rejects floats, booleans, leading zeros, signs, whitespace, scientific notation,
    zero/negative values, and integers exceeding uint64 max.
    """
    if type(raw) is int:
        if 1 <= raw <= MAX_UINT64:
            return raw
        raise ValueError(f"atomic USDC amount out of uint64 bounds: {raw}")

    if type(raw) is str:
        if not _CANONICAL_UINT_RE.fullmatch(raw):
            raise ValueError(f"non-canonical atomic USDC string: {raw!r}")
        val = int(raw)
        if 1 <= val <= MAX_UINT64:
            return val
        raise ValueError(f"atomic USDC amount out of uint64 bounds: {val}")

    raise ValueError(f"unsupported atomic USDC type: {type(raw).__name__}")


def is_valid_evm_address(addr: Any) -> bool:
    """Return True iff addr is a 42-character 0x-prefixed hex EVM address."""
    return type(addr) is str and bool(_EVM_ADDRESS_RE.fullmatch(addr))
PY

cat > "${PKG}/pricing.py" <<'PY'
"""Thread-safe endpoint pricing table and signed 402 quote issuance."""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from .resources import is_canonical_resource
from .units import is_valid_evm_address, parse_atomic_usdc

INITIAL_PRICES: dict[str, int] = {
    "/api/v1/quote-feed": 50000,
    "/api/v1/report": 250000,
    "/api/v1/batch-score": 1000000,
}


@dataclass(frozen=True)
class PriceEntry:
    resource: str
    price_atomic: int
    price_version: int


def sign_quote_fields(
    quote_secret: str,
    quote_id: str,
    resource: str,
    price_atomic: int,
    price_version: int,
    payee: str,
    expires_at: int,
) -> str:
    msg = f"{quote_id}|{resource}|{price_atomic}|{price_version}|{payee.lower()}|{expires_at}"
    return hmac.new(
        quote_secret.encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class PricingRegistry:
    """Thread-safe in-memory pricing and quote store with version tracking."""

    def __init__(self, quote_secret: str, payee: str, quote_ttl_sec: int = 300) -> None:
        if not is_valid_evm_address(payee):
            raise ValueError(f"invalid server payee address: {payee!r}")
        self._lock = threading.Lock()
        self._quote_secret = quote_secret
        self._payee = payee
        self._quote_ttl_sec = quote_ttl_sec
        self._prices: dict[str, PriceEntry] = {
            res: PriceEntry(resource=res, price_atomic=price, price_version=1)
            for res, price in INITIAL_PRICES.items()
        }

    def is_known_resource(self, resource: str) -> bool:
        with self._lock:
            return resource in self._prices

    def get_price_entry(self, resource: str) -> PriceEntry:
        with self._lock:
            entry = self._prices.get(resource)
            if entry is None:
                raise KeyError(f"unknown resource: {resource}")
            return entry

    def update_price(self, resource: str, raw_price: Any) -> PriceEntry:
        if not is_canonical_resource(resource):
            raise ValueError(f"non-canonical resource: {resource!r}")
        price_atomic = parse_atomic_usdc(raw_price)
        with self._lock:
            if resource not in self._prices:
                raise KeyError(f"unknown resource: {resource}")
            prev = self._prices[resource]
            updated = PriceEntry(
                resource=resource,
                price_atomic=price_atomic,
                price_version=prev.price_version + 1,
            )
            self._prices[resource] = updated
            return updated

    def issue_quote(self, resource: str, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time()) if now is None else int(now)
        entry = self.get_price_entry(resource)
        quote_id = str(uuid.uuid4())
        expires_at = ts + self._quote_ttl_sec
        sig = sign_quote_fields(
            quote_secret=self._quote_secret,
            quote_id=quote_id,
            resource=entry.resource,
            price_atomic=entry.price_atomic,
            price_version=entry.price_version,
            payee=self._payee,
            expires_at=expires_at,
        )
        return {
            "quote_id": quote_id,
            "resource": entry.resource,
            "price_atomic": entry.price_atomic,
            "price_version": entry.price_version,
            "asset": "USDC",
            "decimals": 6,
            "payee": self._payee,
            "expires_at": expires_at,
            "signature": sig,
        }

    def verify_quote_signature(self, quote: dict[str, Any]) -> bool:
        try:
            quote_id = quote["quote_id"]
            resource = quote["resource"]
            price_atomic = parse_atomic_usdc(quote["price_atomic"])
            price_version = quote["price_version"]
            payee = quote["payee"]
            expires_at = quote["expires_at"]
            provided_sig = quote["signature"]
        except (KeyError, TypeError, ValueError):
            return False

        if type(quote_id) is not str or not quote_id:
            return False
        if not is_canonical_resource(resource):
            return False
        if type(price_version) is not int or price_version < 1:
            return False
        if not is_valid_evm_address(payee):
            return False
        if type(expires_at) is not int:
            return False
        if type(provided_sig) is not str or not provided_sig:
            return False

        expected = sign_quote_fields(
            quote_secret=self._quote_secret,
            quote_id=quote_id,
            resource=resource,
            price_atomic=price_atomic,
            price_version=price_version,
            payee=payee,
            expires_at=expires_at,
        )
        return hmac.compare_digest(expected, provided_sig)
PY

cat > "${PKG}/receipts.py" <<'PY'
"""Hardened payment receipt verification and atomic global replay guard."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from .pricing import PricingRegistry
from .resources import is_canonical_resource
from .units import is_valid_evm_address, parse_atomic_usdc

_TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    status_code: int
    error: str | None = None
    amount_atomic: int = 0
    tx_hash: str = ""


def compute_receipt_signature(
    facilitator_secret: str,
    tx_hash: str,
    quote_id: str,
    resource: str,
    amount_raw: Any,
    payee: str,
    asset: str,
    timestamp: int,
) -> str:
    msg = f"{tx_hash}|{quote_id}|{resource}|{amount_raw}|{payee.lower()}|{asset}|{timestamp}"
    return hmac.new(
        facilitator_secret.encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def decode_receipt_header(header_value: str) -> dict[str, Any]:
    raw = header_value.strip()
    if not raw:
        raise ValueError("empty receipt header")
    if raw.startswith("{"):
        parsed = json.loads(raw)
    else:
        padded = raw + "=" * (-len(raw) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        parsed = json.loads(decoded)
    if not isinstance(parsed, dict):
        raise ValueError("receipt must be a JSON object")
    return parsed


class ReceiptVerifier:
    """Verifies facilitator-signed x402 payment receipts with atomic global replay protection."""

    def __init__(
        self,
        pricing: PricingRegistry,
        facilitator_secret: str,
        payee: str,
    ) -> None:
        if not is_valid_evm_address(payee):
            raise ValueError(f"invalid server payee address: {payee!r}")
        self._pricing = pricing
        self._facilitator_secret = facilitator_secret
        self._payee = payee
        self._payee_lower = payee.lower()
        self._lock = threading.Lock()
        self._consumed_tx_hashes: set[str] = set()

    def verify_and_consume(
        self,
        requested_resource: str,
        receipt: dict[str, Any],
        now: int | None = None,
    ) -> VerificationResult:
        ts = int(time.time()) if now is None else int(now)

        if not is_canonical_resource(requested_resource):
            return VerificationResult(False, 400, "invalid_resource")

        required_fields = (
            "tx_hash",
            "quote_id",
            "resource",
            "amount_atomic",
            "payee",
            "asset",
            "timestamp",
            "quote",
            "signature",
        )
        for field in required_fields:
            if field not in receipt:
                return VerificationResult(False, 400, f"missing_field:{field}")

        tx_hash = receipt["tx_hash"]
        quote_id = receipt["quote_id"]
        receipt_resource = receipt["resource"]
        receipt_payee = receipt["payee"]
        asset = receipt["asset"]
        provided_sig = receipt["signature"]
        receipt_ts = receipt["timestamp"]

        if type(tx_hash) is not str or not _TX_HASH_RE.fullmatch(tx_hash):
            return VerificationResult(False, 400, "invalid_tx_hash")
        if type(quote_id) is not str or not quote_id:
            return VerificationResult(False, 400, "invalid_quote_id")
        if type(provided_sig) is not str or not provided_sig:
            return VerificationResult(False, 400, "invalid_signature_format")
        if type(receipt_ts) is not int:
            return VerificationResult(False, 400, "invalid_timestamp")
        if asset != "USDC":
            return VerificationResult(False, 402, "unsupported_asset")

        try:
            amount_atomic = parse_atomic_usdc(receipt["amount_atomic"])
        except ValueError:
            return VerificationResult(False, 400, "invalid_amount")

        if not is_valid_evm_address(receipt_payee):
            return VerificationResult(False, 400, "invalid_payee")
        if receipt_payee.lower() != self._payee_lower:
            return VerificationResult(False, 402, "payee_mismatch")

        if not is_canonical_resource(receipt_resource):
            return VerificationResult(False, 400, "non_canonical_receipt_resource")
        if receipt_resource != requested_resource:
            return VerificationResult(False, 402, "resource_mismatch")

        expected_sig = compute_receipt_signature(
            facilitator_secret=self._facilitator_secret,
            tx_hash=tx_hash,
            quote_id=quote_id,
            resource=receipt_resource,
            amount_raw=receipt["amount_atomic"],
            payee=receipt_payee,
            asset=asset,
            timestamp=receipt_ts,
        )
        if not hmac.compare_digest(expected_sig, provided_sig):
            return VerificationResult(False, 402, "invalid_receipt_signature")

        quote = receipt["quote"]
        if not isinstance(quote, dict):
            return VerificationResult(False, 400, "invalid_quote")

        if not self._pricing.verify_quote_signature(quote):
            return VerificationResult(False, 402, "invalid_quote_signature")

        if quote.get("quote_id") != quote_id:
            return VerificationResult(False, 402, "quote_id_mismatch")

        quote_payee = quote.get("payee")
        if not is_valid_evm_address(quote_payee) or quote_payee.lower() != self._payee_lower:
            return VerificationResult(False, 402, "quote_payee_mismatch")

        quote_resource = quote.get("resource")
        if not is_canonical_resource(quote_resource) or quote_resource != requested_resource:
            return VerificationResult(False, 402, "quote_resource_mismatch")

        expires_at = quote["expires_at"]
        if expires_at <= ts:
            return VerificationResult(False, 402, "quote_expired")

        quote_price = parse_atomic_usdc(quote["price_atomic"])
        quote_version = quote["price_version"]

        try:
            current_entry = self._pricing.get_price_entry(requested_resource)
        except KeyError:
            return VerificationResult(False, 404, "unknown_resource")

        if quote_version != current_entry.price_version or quote_price < current_entry.price_atomic:
            return VerificationResult(False, 402, "stale_quote")

        required_amount = max(current_entry.price_atomic, quote_price)
        if amount_atomic < required_amount:
            return VerificationResult(False, 402, "insufficient_payment")

        tx_norm = tx_hash.lower()
        with self._lock:
            if tx_norm in self._consumed_tx_hashes:
                return VerificationResult(False, 409, "receipt_replayed")
            self._consumed_tx_hashes.add(tx_norm)

        return VerificationResult(True, 200, None, amount_atomic=amount_atomic, tx_hash=tx_norm)
PY

cat > "${PKG}/server.py" <<'PY'
"""Threaded HTTP 402 payment-verification server."""

from __future__ import annotations

import hmac
import json
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .pricing import PricingRegistry
from .receipts import ReceiptVerifier, decode_receipt_header
from .resources import normalize_resource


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
            canonical_path = normalize_resource(self.path)
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_path", "detail": str(exc)})
            return

        if canonical_path == "/health":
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

        if canonical_path not in ENDPOINT_PAYLOADS:
            self._send_json(404, {"error": "not_found"})
            return

        receipt_hdr = self.headers.get("X-Payment-Receipt")
        if not receipt_hdr:
            quote = server.pricing.issue_quote(canonical_path)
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

        result = server.verifier.verify_and_consume(canonical_path, receipt)
        if not result.ok:
            extra = {"X-Payment-Required": "x402"} if result.status_code == 402 else None
            self._send_json(
                result.status_code,
                {"error": result.error or "payment_rejected"},
                extra_headers=extra,
            )
            return

        payload = dict(ENDPOINT_PAYLOADS[canonical_path])
        payload["paid_atomic"] = result.amount_atomic
        payload["tx_hash"] = result.tx_hash
        self._send_json(200, payload)

    def do_POST(self) -> None:
        server: X402HTTPServer = self.server  # type: ignore[assignment]
        try:
            canonical_path = normalize_resource(self.path)
        except ValueError as exc:
            self._send_json(400, {"error": "invalid_path", "detail": str(exc)})
            return

        if canonical_path != "/admin/price":
            self._send_json(404, {"error": "not_found"})
            return

        auth = self.headers.get("Authorization", "")
        expected_auth = f"Bearer {server.config.admin_token}"
        if not hmac.compare_digest(auth, expected_auth):
            self._send_json(401, {"error": "unauthorized"})
            return

        try:
            body = self._read_json_body()
            if "resource" not in body or "price_atomic" not in body:
                raise ValueError("missing resource or price_atomic")
            if type(body["resource"]) is not str:
                raise ValueError("resource must be a string")
            target_resource = normalize_resource(body["resource"])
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
PY

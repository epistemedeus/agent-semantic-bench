"""Payment receipt verification and replay tracking."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

from .pricing import PricingRegistry
from .units import parse_atomic_usdc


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
    """Verifies facilitator-signed x402 payment receipts."""

    def __init__(
        self,
        pricing: PricingRegistry,
        facilitator_secret: str,
        payee: str,
    ) -> None:
        self._pricing = pricing
        self._facilitator_secret = facilitator_secret
        self._payee = payee
        # BUG (Defect B): Tracks (tx_hash, resource) per-endpoint without case normalization
        # or a thread lock, enabling cross-endpoint and concurrent replay.
        self._seen_by_endpoint: set[tuple[str, str]] = set()

    def verify_and_consume(
        self,
        requested_resource: str,
        receipt: dict[str, Any],
        now: int | None = None,
    ) -> VerificationResult:
        ts = int(time.time()) if now is None else int(now)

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

        tx_hash = str(receipt["tx_hash"])
        quote_id = str(receipt["quote_id"])
        receipt_resource = str(receipt["resource"])
        receipt_payee = str(receipt["payee"])
        asset = str(receipt["asset"])
        provided_sig = str(receipt["signature"])

        if asset != "USDC":
            return VerificationResult(False, 402, "unsupported_asset")

        try:
            receipt_ts = int(receipt["timestamp"])
            amount_atomic = parse_atomic_usdc(receipt["amount_atomic"])
        except (TypeError, ValueError):
            return VerificationResult(False, 400, "invalid_amount")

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

        if str(quote.get("quote_id")) != quote_id:
            return VerificationResult(False, 402, "quote_id_mismatch")

        try:
            expires_at = int(quote["expires_at"])
            quote_price = parse_atomic_usdc(quote["price_atomic"])
        except (KeyError, TypeError, ValueError):
            return VerificationResult(False, 400, "invalid_quote_fields")

        if expires_at <= ts:
            return VerificationResult(False, 402, "quote_expired")

        # BUG (Defect A): Only checks amount against quote's own price_atomic,
        # ignoring price increases / newer price_version in PricingRegistry!
        if amount_atomic < quote_price:
            return VerificationResult(False, 402, "insufficient_payment")

        # BUG (Defect D): Never verifies receipt_payee or quote["payee"] against self._payee!

        # BUG (Defect B): Never binds receipt_resource or quote["resource"] to requested_resource,
        # and keys replay detection by (tx_hash, requested_resource) without locking!
        key = (tx_hash, requested_resource)
        if key in self._seen_by_endpoint:
            return VerificationResult(False, 409, "receipt_replayed")

        self._seen_by_endpoint.add(key)
        return VerificationResult(True, 200, None, amount_atomic=amount_atomic, tx_hash=tx_hash)

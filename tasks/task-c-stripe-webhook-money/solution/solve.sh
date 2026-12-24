#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"

cat > "${APP_DIR}/billing_ledger/signatures.py" <<'PY'
"""Webhook signature verification helpers."""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from typing import Optional

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class SignatureError(ValueError):
    """Raised when a Billing-Signature header is missing or invalid."""


def parse_signature_header(header_value: Optional[str]) -> tuple[int, list[str]]:
    if not header_value or not isinstance(header_value, str):
        raise SignatureError("missing Billing-Signature header")

    timestamps: list[str] = []
    v1_sigs: list[str] = []

    for raw_part in header_value.split(","):
        part = raw_part.strip()
        if not part:
            continue
        if "=" not in part:
            raise SignatureError("malformed signature segment")
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key == "t":
            timestamps.append(value)
        elif key == "v1":
            if not HEX64_RE.match(value):
                raise SignatureError("invalid v1 signature format")
            v1_sigs.append(value.lower())

    if len(timestamps) != 1:
        raise SignatureError("signature header must contain exactly one t parameter")

    ts_raw = timestamps[0]
    if not ts_raw.isdigit():
        raise SignatureError("timestamp t must be an unsigned base-10 integer")

    if not v1_sigs:
        raise SignatureError("signature header requires at least one v1 signature")

    return int(ts_raw), v1_sigs


def verify_webhook_signature(
    raw_body: bytes,
    header_value: Optional[str],
    secret: str,
    tolerance_seconds: int = 300,
    now: Optional[float] = None,
) -> None:
    """Verify Billing-Signature over the exact raw HTTP body bytes."""
    timestamp, v1_sigs = parse_signature_header(header_value)
    current_ts = int(time.time()) if now is None else int(now)

    if abs(current_ts - timestamp) > tolerance_seconds:
        raise SignatureError("signature timestamp outside replay tolerance window")

    signed_payload = f"{timestamp}.".encode("ascii") + raw_body
    expected = hmac.new(
        secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest().lower()

    matched = False
    for candidate in v1_sigs:
        if hmac.compare_digest(candidate, expected):
            matched = True
    if not matched:
        raise SignatureError("signature mismatch")
PY

cat > "${APP_DIR}/billing_ledger/currencies.py" <<'PY'
"""Currency metadata and exact decimal <-> minor-unit conversion."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Any

DECIMAL_STR_RE = re.compile(r"^\d+(?:\.\d+)?$")


class CurrencyError(ValueError):
    """Raised for unsupported currencies or invalid monetary amounts."""


@dataclass(frozen=True)
class CurrencySpec:
    code: str
    decimals: int
    default_dispute_fee_minor: int

    @property
    def scale(self) -> int:
        return 10 ** self.decimals


SUPPORTED_CURRENCIES: dict[str, CurrencySpec] = {
    "USD": CurrencySpec(code="USD", decimals=2, default_dispute_fee_minor=1500),
    "JPY": CurrencySpec(code="JPY", decimals=0, default_dispute_fee_minor=2000),
    "USDC": CurrencySpec(code="USDC", decimals=6, default_dispute_fee_minor=15_000_000),
}


def get_currency(code: Any) -> CurrencySpec:
    if not isinstance(code, str) or code not in SUPPORTED_CURRENCIES:
        raise CurrencyError(f"unsupported currency: {code!r}")
    return SUPPORTED_CURRENCIES[code]


def _parse_decimal_to_minor(spec: CurrencySpec, amount_decimal: Any) -> int:
    if not isinstance(amount_decimal, str) or not DECIMAL_STR_RE.match(amount_decimal):
        raise CurrencyError(f"invalid amount_decimal: {amount_decimal!r}")

    if "." in amount_decimal:
        if spec.decimals == 0:
            raise CurrencyError(f"{spec.code} does not allow fractional digits")
        _, frac = amount_decimal.split(".", 1)
        if len(frac) > spec.decimals:
            raise CurrencyError(
                f"precision exceeded for {spec.code}: max {spec.decimals} decimal places"
            )

    scaled = Decimal(amount_decimal) * Decimal(spec.scale)
    minor = int(scaled)
    if Decimal(minor) != scaled:
        raise CurrencyError("non-exact minor unit conversion")
    if minor <= 0:
        raise CurrencyError("amount must be positive")
    return minor


def parse_amount_minor(
    currency_code: str,
    amount_decimal: Any = None,
    amount_minor: Any = None,
) -> int:
    """Parse an event amount into positive integer minor units."""
    spec = get_currency(currency_code)

    if amount_decimal is None and amount_minor is None:
        raise CurrencyError("amount_decimal or amount_minor is required")

    parsed_minor: int | None = None
    if amount_minor is not None:
        if isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
            raise CurrencyError("amount_minor must be an exact integer")
        if amount_minor <= 0:
            raise CurrencyError("amount must be positive")
        parsed_minor = amount_minor

    parsed_from_dec: int | None = None
    if amount_decimal is not None:
        parsed_from_dec = _parse_decimal_to_minor(spec, amount_decimal)

    if parsed_minor is not None and parsed_from_dec is not None:
        if parsed_minor != parsed_from_dec:
            raise CurrencyError("amount_minor and amount_decimal disagree")
        return parsed_minor

    return parsed_minor if parsed_minor is not None else int(parsed_from_dec or 0)


def format_minor_units(currency_code: str, minor: int) -> str:
    """Format an integer minor-unit balance as an exact decimal string."""
    spec = get_currency(currency_code)
    if spec.decimals == 0:
        return str(minor)

    sign = "-" if minor < 0 else ""
    abs_val = abs(minor)
    whole, frac = divmod(abs_val, spec.scale)
    return f"{sign}{whole}.{frac:0{spec.decimals}d}"
PY

cat > "${APP_DIR}/billing_ledger/idempotency.py" <<'PY'
"""Webhook event idempotency tracking."""

from __future__ import annotations

from typing import Optional


class IdempotencyStore:
    """Tracks processed webhook event IDs and idempotency keys."""

    def __init__(self) -> None:
        self._by_event_id: dict[str, str] = {}
        self._by_idem_key: dict[str, str] = {}

    def lookup(self, event_id: str, idempotency_key: str) -> Optional[str]:
        orig = self._by_event_id.get(event_id)
        if orig is not None:
            return orig
        return self._by_idem_key.get(idempotency_key)

    def record(self, event_id: str, idempotency_key: str) -> None:
        self._by_event_id[event_id] = event_id
        self._by_idem_key[idempotency_key] = event_id
PY

cat > "${APP_DIR}/billing_ledger/ledger.py" <<'PY'
"""Multi-currency merchant billing ledger."""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
import time
from typing import Any

from .currencies import (
    CurrencyError,
    format_minor_units,
    get_currency,
    parse_amount_minor,
)
from .idempotency import IdempotencyStore


class LedgerError(Exception):
    """Base error with an associated HTTP status code."""

    def __init__(self, message: str, status_code: int = 400, code: str = "ledger_error") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


@dataclass
class BalanceBucket:
    currency: str
    available_minor: int = 0
    held_minor: int = 0


@dataclass
class DisputeRecord:
    dispute_id: str
    charge_id: str
    currency: str
    amount_minor: int
    fee_minor: int
    status: str = "open"


@dataclass
class ChargeRecord:
    charge_id: str
    merchant_id: str
    currency: str
    captured_minor: int
    refunded_minor: int = 0
    disputed_active_minor: int = 0
    disputed_lost_minor: int = 0
    dispute_ids: list[str] = field(default_factory=list)

    @property
    def refundable_minor(self) -> int:
        return (
            self.captured_minor
            - self.refunded_minor
            - self.disputed_active_minor
            - self.disputed_lost_minor
        )


class BillingLedger:
    """Thread-safe in-memory merchant ledger driven by signed billing webhooks."""

    def __init__(self, audit_delay_sec: float = 0.015) -> None:
        self._audit_delay_sec = audit_delay_sec
        self._lock = threading.RLock()
        self._idempotency = IdempotencyStore()
        self._balances: dict[tuple[str, str], BalanceBucket] = {}
        self._charges: dict[str, ChargeRecord] = {}
        self._refunds: set[str] = set()
        self._disputes: dict[str, DisputeRecord] = {}

    def _bucket(self, merchant_id: str, currency: str) -> BalanceBucket:
        key = (merchant_id, currency)
        bucket = self._balances.get(key)
        if bucket is None:
            bucket = BalanceBucket(currency=currency)
            self._balances[key] = bucket
        return bucket

    def process_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise LedgerError("event payload must be a JSON object", 400, "invalid_payload")

        event_id = payload.get("event_id")
        if not isinstance(event_id, str) or not event_id.strip():
            raise LedgerError("event_id must be a non-empty string", 400, "invalid_event_id")

        raw_idem = payload.get("idempotency_key")
        if raw_idem is None:
            idempotency_key = event_id
        elif isinstance(raw_idem, str) and raw_idem.strip():
            idempotency_key = raw_idem
        else:
            raise LedgerError("idempotency_key must be a non-empty string", 400, "invalid_idempotency_key")

        event_type = payload.get("type")
        data = payload.get("data")
        if not isinstance(event_type, str) or not isinstance(data, dict):
            raise LedgerError("event requires string type and object data", 400, "invalid_event")

        with self._lock:
            original = self._idempotency.lookup(event_id, idempotency_key)
            if original is not None:
                return {
                    "status": "duplicate",
                    "event_id": event_id,
                    "idempotency_key": idempotency_key,
                    "original_event_id": original,
                }

            if self._audit_delay_sec > 0:
                time.sleep(self._audit_delay_sec)

            result = self._apply_event(event_type, data)
            self._idempotency.record(event_id, idempotency_key)
            return {
                "status": "processed",
                "event_id": event_id,
                "idempotency_key": idempotency_key,
                "type": event_type,
                "result": result,
            }

    def _apply_event(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        if event_type == "charge.succeeded":
            return self._handle_charge_succeeded(data)
        if event_type == "refund.created":
            return self._handle_refund_created(data)
        if event_type == "charge.dispute.created":
            return self._handle_dispute_created(data)
        if event_type == "charge.dispute.won":
            return self._handle_dispute_won(data)
        if event_type == "charge.dispute.lost":
            return self._handle_dispute_lost(data)
        raise LedgerError(f"unsupported event type: {event_type}", 400, "unsupported_event")

    def _handle_charge_succeeded(self, data: dict[str, Any]) -> dict[str, Any]:
        charge_id = data.get("charge_id")
        merchant_id = data.get("merchant_id")
        currency = data.get("currency")
        if not isinstance(charge_id, str) or not charge_id:
            raise LedgerError("charge_id is required", 400, "invalid_charge_id")
        if not isinstance(merchant_id, str) or not merchant_id:
            raise LedgerError("merchant_id is required", 400, "invalid_merchant_id")
        if charge_id in self._charges:
            raise LedgerError("charge already exists", 409, "duplicate_charge")

        try:
            spec = get_currency(currency)
            amount = parse_amount_minor(
                spec.code,
                amount_decimal=data.get("amount_decimal"),
                amount_minor=data.get("amount_minor"),
            )
        except CurrencyError as exc:
            raise LedgerError(str(exc), 400, "invalid_amount") from exc

        bucket = self._bucket(merchant_id, spec.code)
        bucket.available_minor += amount
        self._charges[charge_id] = ChargeRecord(
            charge_id=charge_id,
            merchant_id=merchant_id,
            currency=spec.code,
            captured_minor=amount,
        )
        return {"charge_id": charge_id, "currency": spec.code, "amount_minor": amount}

    def _handle_refund_created(self, data: dict[str, Any]) -> dict[str, Any]:
        refund_id = data.get("refund_id")
        charge_id = data.get("charge_id")
        if not isinstance(refund_id, str) or not refund_id:
            raise LedgerError("refund_id is required", 400, "invalid_refund_id")
        if not isinstance(charge_id, str) or not charge_id:
            raise LedgerError("charge_id is required", 400, "invalid_charge_id")
        if refund_id in self._refunds:
            raise LedgerError("refund already exists", 409, "duplicate_refund")

        charge = self._charges.get(charge_id)
        if charge is None:
            raise LedgerError("charge not found", 404, "charge_not_found")

        req_currency = data.get("currency")
        if req_currency is not None and req_currency != charge.currency:
            raise LedgerError("currency mismatch", 400, "currency_mismatch")

        try:
            amount = parse_amount_minor(
                charge.currency,
                amount_decimal=data.get("amount_decimal"),
                amount_minor=data.get("amount_minor"),
            )
        except CurrencyError as exc:
            raise LedgerError(str(exc), 400, "invalid_amount") from exc

        if amount > charge.refundable_minor:
            raise LedgerError(
                "refund exceeds refundable balance", 409, "refund_exceeds_refundable"
            )

        bucket = self._bucket(charge.merchant_id, charge.currency)
        bucket.available_minor -= amount
        charge.refunded_minor += amount
        self._refunds.add(refund_id)
        return {"refund_id": refund_id, "charge_id": charge_id, "amount_minor": amount}

    def _handle_dispute_created(self, data: dict[str, Any]) -> dict[str, Any]:
        dispute_id = data.get("dispute_id")
        charge_id = data.get("charge_id")
        if not isinstance(dispute_id, str) or not dispute_id:
            raise LedgerError("dispute_id is required", 400, "invalid_dispute_id")
        if not isinstance(charge_id, str) or not charge_id:
            raise LedgerError("charge_id is required", 400, "invalid_charge_id")
        if dispute_id in self._disputes:
            raise LedgerError("dispute already exists", 409, "duplicate_dispute")

        charge = self._charges.get(charge_id)
        if charge is None:
            raise LedgerError("charge not found", 404, "charge_not_found")

        req_currency = data.get("currency")
        if req_currency is not None and req_currency != charge.currency:
            raise LedgerError("currency mismatch", 400, "currency_mismatch")

        spec = get_currency(charge.currency)
        try:
            amount = parse_amount_minor(
                charge.currency,
                amount_decimal=data.get("amount_decimal"),
                amount_minor=data.get("amount_minor"),
            )
        except CurrencyError as exc:
            raise LedgerError(str(exc), 400, "invalid_amount") from exc

        fee_minor = data.get("fee_minor", spec.default_dispute_fee_minor)
        if isinstance(fee_minor, bool) or not isinstance(fee_minor, int) or fee_minor < 0:
            raise LedgerError("fee_minor must be a non-negative integer", 400, "invalid_fee")

        if amount > charge.refundable_minor:
            raise LedgerError(
                "dispute exceeds refundable charge balance", 409, "dispute_exceeds_refundable"
            )

        bucket = self._bucket(charge.merchant_id, charge.currency)
        bucket.available_minor -= amount + fee_minor
        bucket.held_minor += amount + fee_minor
        charge.disputed_active_minor += amount
        charge.dispute_ids.append(dispute_id)
        self._disputes[dispute_id] = DisputeRecord(
            dispute_id=dispute_id,
            charge_id=charge_id,
            currency=charge.currency,
            amount_minor=amount,
            fee_minor=fee_minor,
            status="open",
        )
        return {
            "dispute_id": dispute_id,
            "charge_id": charge_id,
            "amount_minor": amount,
            "fee_minor": fee_minor,
        }

    def _handle_dispute_won(self, data: dict[str, Any]) -> dict[str, Any]:
        dispute_id = data.get("dispute_id")
        if not isinstance(dispute_id, str) or not dispute_id:
            raise LedgerError("dispute_id is required", 400, "invalid_dispute_id")
        dispute = self._disputes.get(dispute_id)
        if dispute is None:
            raise LedgerError("dispute not found", 404, "dispute_not_found")
        if dispute.status != "open":
            raise LedgerError("dispute is already resolved", 409, "dispute_already_resolved")

        charge = self._charges[dispute.charge_id]
        bucket = self._bucket(charge.merchant_id, charge.currency)
        dispute.status = "won"
        charge.disputed_active_minor -= dispute.amount_minor
        release_total = dispute.amount_minor + dispute.fee_minor
        bucket.held_minor -= release_total
        bucket.available_minor += release_total
        return {"dispute_id": dispute_id, "status": "won"}

    def _handle_dispute_lost(self, data: dict[str, Any]) -> dict[str, Any]:
        dispute_id = data.get("dispute_id")
        if not isinstance(dispute_id, str) or not dispute_id:
            raise LedgerError("dispute_id is required", 400, "invalid_dispute_id")
        dispute = self._disputes.get(dispute_id)
        if dispute is None:
            raise LedgerError("dispute not found", 404, "dispute_not_found")
        if dispute.status != "open":
            raise LedgerError("dispute is already resolved", 409, "dispute_already_resolved")

        charge = self._charges[dispute.charge_id]
        bucket = self._bucket(charge.merchant_id, charge.currency)
        dispute.status = "lost"
        charge.disputed_active_minor -= dispute.amount_minor
        charge.disputed_lost_minor += dispute.amount_minor
        release_total = dispute.amount_minor + dispute.fee_minor
        bucket.held_minor -= release_total
        return {"dispute_id": dispute_id, "status": "lost"}

    def get_merchant_balances(self, merchant_id: str) -> dict[str, Any]:
        with self._lock:
            balances: dict[str, Any] = {}
            for (m_id, currency), bucket in sorted(self._balances.items()):
                if m_id != merchant_id:
                    continue
                spec = get_currency(currency)
                balances[currency] = {
                    "currency": currency,
                    "decimals": spec.decimals,
                    "available_minor": bucket.available_minor,
                    "held_minor": bucket.held_minor,
                    "available_decimal": format_minor_units(currency, bucket.available_minor),
                    "held_decimal": format_minor_units(currency, bucket.held_minor),
                }
            return {"merchant_id": merchant_id, "balances": balances}

    def get_charge(self, charge_id: str) -> dict[str, Any]:
        with self._lock:
            charge = self._charges.get(charge_id)
            if charge is None:
                raise LedgerError("charge not found", 404, "charge_not_found")
            disputes = {
                d_id: {
                    "dispute_id": self._disputes[d_id].dispute_id,
                    "amount_minor": self._disputes[d_id].amount_minor,
                    "fee_minor": self._disputes[d_id].fee_minor,
                    "status": self._disputes[d_id].status,
                }
                for d_id in charge.dispute_ids
            }
            return {
                "charge_id": charge.charge_id,
                "merchant_id": charge.merchant_id,
                "currency": charge.currency,
                "captured_minor": charge.captured_minor,
                "refunded_minor": charge.refunded_minor,
                "disputed_active_minor": charge.disputed_active_minor,
                "disputed_lost_minor": charge.disputed_lost_minor,
                "refundable_minor": charge.refundable_minor,
                "disputes": disputes,
            }
PY

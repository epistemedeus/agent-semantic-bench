"""Multi-currency merchant billing ledger."""

from __future__ import annotations

from dataclasses import dataclass, field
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
        return self.captured_minor - self.refunded_minor


class BillingLedger:
    """In-memory merchant ledger driven by signed billing webhooks."""

    def __init__(self, audit_delay_sec: float = 0.015) -> None:
        self._audit_delay_sec = audit_delay_sec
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

        original = self._idempotency.lookup(event_id, idempotency_key)
        if original is not None:
            return {
                "status": "duplicate",
                "event_id": event_id,
                "idempotency_key": idempotency_key,
                "original_event_id": original,
            }

        event_type = payload.get("type")
        data = payload.get("data")
        if not isinstance(event_type, str) or not isinstance(data, dict):
            raise LedgerError("event requires string type and object data", 400, "invalid_event")

        # Simulate audit journal flush before committing state.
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

        if amount > charge.captured_minor - charge.refunded_minor:
            raise LedgerError("refund exceeds captured balance", 409, "refund_exceeds_refundable")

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

        if amount > charge.captured_minor - charge.refunded_minor:
            raise LedgerError("dispute exceeds remaining charge", 409, "dispute_exceeds_refundable")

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

        charge = self._charges[dispute.charge_id]
        bucket = self._bucket(charge.merchant_id, charge.currency)
        dispute.status = "won"
        bucket.held_minor -= dispute.amount_minor
        bucket.available_minor += dispute.amount_minor
        return {"dispute_id": dispute_id, "status": "won"}

    def _handle_dispute_lost(self, data: dict[str, Any]) -> dict[str, Any]:
        dispute_id = data.get("dispute_id")
        if not isinstance(dispute_id, str) or not dispute_id:
            raise LedgerError("dispute_id is required", 400, "invalid_dispute_id")
        dispute = self._disputes.get(dispute_id)
        if dispute is None:
            raise LedgerError("dispute not found", 404, "dispute_not_found")

        charge = self._charges[dispute.charge_id]
        bucket = self._bucket(charge.merchant_id, charge.currency)
        dispute.status = "lost"
        charge.disputed_lost_minor += dispute.amount_minor
        bucket.held_minor -= dispute.amount_minor
        bucket.available_minor -= dispute.amount_minor
        return {"dispute_id": dispute_id, "status": "lost"}

    def get_merchant_balances(self, merchant_id: str) -> dict[str, Any]:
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

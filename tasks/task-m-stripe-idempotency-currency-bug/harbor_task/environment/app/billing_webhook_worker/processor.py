"""Webhook event processor."""

from __future__ import annotations

import time
from typing import Any

from .currencies import (
    format_major_from_float,
    minor_to_major_float,
    validate_payment_fields,
)
from .db import BillingStore


class WebhookProcessor:
    """Starter processor with race conditions, 100x rounding bugs, and HTTP 200 fallbacks."""

    def __init__(self, store: BillingStore) -> None:
        self.store = store

    def process_event(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any], str]:
        event_id = str(payload.get("event_id") or idempotency_key or "evt_unknown")
        event_type = str(payload.get("event_type") or "payment.succeeded")
        account_id = str(payload.get("account_id") or "acct_default")
        currency, amount_minor = validate_payment_fields(payload)

        # Starter bug: non-atomic check-then-act race window and ignores payload conflicts.
        if self.store.has_event(event_id):
            bal = self.store.get_blended_balance(account_id)
            return (
                200,
                {
                    "status": "ok",
                    "replayed": True,
                    "event_id": event_id,
                    "event_type": event_type,
                    "account_id": account_id,
                    "currency": currency,
                    "amount_minor": amount_minor,
                    "amount_major": format_major_from_float(
                        minor_to_major_float(amount_minor, currency), currency
                    ),
                    "balance_major": format_major_from_float(bal, currency),
                },
                "replayed",
            )

        # Yield briefly to expose non-atomic concurrent delivery race.
        time.sleep(0.01)

        delta_major = minor_to_major_float(amount_minor, currency)
        if event_type in ("refund.succeeded", "charge.dispute.created"):
            delta_major = -delta_major

        new_balance = self.store.record_blended_delta(
            event_id=event_id,
            account_id=account_id,
            currency=currency,
            delta_major=delta_major,
        )
        return (
            200,
            {
                "status": "ok",
                "replayed": False,
                "event_id": event_id,
                "event_type": event_type,
                "account_id": account_id,
                "currency": currency,
                "amount_minor": amount_minor,
                "amount_major": format_major_from_float(abs(delta_major), currency),
                "balance_major": format_major_from_float(new_balance, currency),
            },
            "processed",
        )

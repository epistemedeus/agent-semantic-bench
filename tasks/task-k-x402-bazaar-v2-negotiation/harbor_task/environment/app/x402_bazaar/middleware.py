"""Merchant x402 v1/v2 payment gate middleware."""

from __future__ import annotations

import base64
import json
from typing import Any

from .bazaar import (
    ROUTE_PRICING,
    build_initial_challenge,
    build_retry_challenge,
)
from .facilitator import FacilitatorService


def encode_payment_response_header(settlement: dict[str, Any]) -> str:
    raw = json.dumps(settlement, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


class X402Middleware:
    """Enforces x402 v1/v2 payment negotiation for paid merchant routes.

    BUGGY STARTER:
    - Calls build_retry_challenge on failed payment retries, dropping PAYMENT-REQUIRED
      extensions.bazaar, v1 outputSchema, and Stripe card_fallback.
    - Omits PAYMENT-RESPONSE receipt header on valid 200 responses.
    """

    def __init__(self, facilitator: FacilitatorService) -> None:
        self.facilitator = facilitator

    def enforce(
        self,
        route: str,
        resource_url: str,
        headers: dict[str, str],
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        spec = ROUTE_PRICING[route]
        required_amount = int(spec["amount_atomic"])

        lowered = {k.lower(): v for k, v in headers.items()}
        v2_header = lowered.get("payment-signature")
        v1_header = lowered.get("x-payment")

        if v2_header is None and v1_header is None:
            resp_headers, body = build_initial_challenge(route, resource_url)
            return 402, resp_headers, body

        if v2_header is not None:
            raw_header = v2_header
            expected_version = 2
        else:
            raw_header = v1_header or ""
            expected_version = 1

        settlement = self.facilitator.settle_header(
            raw_header=raw_header,
            required_amount_atomic=required_amount,
            expected_version=expected_version,
        )
        if not settlement.get("success"):
            # BUG: retry 402 drops PAYMENT-REQUIRED header, extensions.bazaar, outputSchema, and card_fallback
            resp_headers, body = build_retry_challenge(
                route,
                resource_url,
                error_message=str(settlement.get("errorReason", "payment_invalid")),
            )
            return 402, resp_headers, body

        # BUG: omits PAYMENT-RESPONSE base64 receipt header
        return 200, {}, settlement

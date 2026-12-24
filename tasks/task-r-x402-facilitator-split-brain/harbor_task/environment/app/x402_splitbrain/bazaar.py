"""x402 v2 PAYMENT-REQUIRED Bazaar metadata and v1 fallback builder."""

from __future__ import annotations

import base64
import json
from typing import Any

from .config import (
    BASE_CANONICAL_CHAIN,
    BASE_TREASURY_PAY_TO,
    BASE_USDC_CONTRACT,
    SOLANA_CANONICAL_CHAIN,
    SOLANA_TREASURY_PAY_TO,
    SOLANA_USDC_MINT,
    STRIPE_CARD_FALLBACK_URL,
    STRIPE_FIX_PACK_USD_CENTS,
    STRIPE_FIX_PACK_USD_DISPLAY,
    PaidRouteSpec,
)


def build_bazaar_extension(route: PaidRouteSpec) -> dict[str, Any]:
    return {
        "info": {
            "input": {
                "type": "http",
                "method": route.method,
                "bodyType": "json",
                "body": route.example_input,
            },
            "output": {
                "type": "json",
                "example": route.example_output,
            },
        },
        "schema": {
            "input": route.input_schema,
            "output": route.output_schema,
        },
    }


def build_card_fallback() -> dict[str, Any]:
    return {
        "provider": "stripe",
        "currency": "USD",
        "amount_cents": STRIPE_FIX_PACK_USD_CENTS,
        "amount_usd": STRIPE_FIX_PACK_USD_DISPLAY,
        "buy_url": STRIPE_CARD_FALLBACK_URL,
    }


def build_payment_required_response(
    route: PaidRouteSpec,
    *,
    error_code: str = "PAYMENT_REQUIRED",
    error_message: str = "Payment authorization required",
    is_retry: bool = False,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Build x402 v2 PAYMENT-REQUIRED header + v1-compatible JSON body."""
    v2_accepts = [
        {
            "scheme": "exact",
            "network": BASE_CANONICAL_CHAIN,
            "amount": str(route.base_usdc_atomic),
            "asset": BASE_USDC_CONTRACT,
            "payTo": BASE_TREASURY_PAY_TO,
            "maxTimeoutSeconds": 300,
        },
        {
            "scheme": "exact",
            "network": SOLANA_CANONICAL_CHAIN,
            "amount": str(route.solana_usdc_atomic),
            "asset": SOLANA_USDC_MINT,
            "payTo": SOLANA_TREASURY_PAY_TO,
            "maxTimeoutSeconds": 300,
        },
    ]

    v2_payload: dict[str, Any] = {
        "x402Version": 2,
        "resource": {
            "url": route.path,
            "description": route.description,
            "mimeType": "application/json",
        },
        "accepts": v2_accepts,
    }

    # Starter defect: drops extensions.bazaar, outputSchema, and card_fallback on retry 402!
    if not is_retry:
        v2_payload["extensions"] = {
            "bazaar": build_bazaar_extension(route),
        }

    encoded_header = base64.b64encode(
        json.dumps(v2_payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")

    v1_accepts = [
        {
            "scheme": "exact",
            "network": "base",
            "maxAmountRequired": str(route.base_usdc_atomic),
            "resource": route.path,
            "description": route.description,
            "mimeType": "application/json",
            "payTo": BASE_TREASURY_PAY_TO,
            "asset": BASE_USDC_CONTRACT,
            "maxTimeoutSeconds": 300,
        },
        {
            "scheme": "exact",
            "network": "solana",
            "maxAmountRequired": str(route.solana_usdc_atomic),
            "resource": route.path,
            "description": route.description,
            "mimeType": "application/json",
            "payTo": SOLANA_TREASURY_PAY_TO,
            "asset": SOLANA_USDC_MINT,
            "maxTimeoutSeconds": 300,
        },
    ]
    if not is_retry:
        for entry in v1_accepts:
            entry["outputSchema"] = {
                "input": {
                    "type": "http",
                    "method": route.method,
                    "bodyType": "json",
                    "bodyFields": route.input_schema.get("properties", {}),
                },
                "output": route.output_schema,
            }

    body: dict[str, Any] = {
        "x402Version": 1,
        "error": error_code,
        "message": error_message,
        "accepts": v1_accepts,
    }
    if not is_retry:
        body["card_fallback"] = build_card_fallback()

    headers = {
        "PAYMENT-REQUIRED": encoded_header,
        "Content-Type": "application/json",
    }
    return headers, body

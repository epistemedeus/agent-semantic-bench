"""x402 v2 PAYMENT-REQUIRED Bazaar extensions, v1 outputSchema, and Stripe USD fallback."""

from __future__ import annotations

import base64
import json
from typing import Any

from .eip712 import BASE_USDC_CONTRACT, TREASURY_PAY_TO

NETWORK_V2 = "eip155:8453"
NETWORK_V1 = "base"

STRIPE_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
STRIPE_OFFERS_URL = "https://samedaydesk.com/#offers"
STRIPE_AMOUNT_USD = "490.00"

ROUTE_PRICING: dict[str, dict[str, Any]] = {
    "/api/v2/audit": {
        "method": "POST",
        "amount_atomic": "500000",
        "description": "Run deterministic security and policy audit on a target bundle",
        "input_example": {"target_url": "https://example.com/mcp", "depth": "standard"},
        "output_example": {"audit_id": "aud_001", "status": "verified", "findings": 0},
        "input_schema": {
            "type": "object",
            "properties": {
                "target_url": {"type": "string", "format": "uri"},
                "depth": {"type": "string", "enum": ["quick", "standard", "deep"]},
            },
            "required": ["target_url"],
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "audit_id": {"type": "string"},
                "status": {"type": "string"},
                "findings": {"type": "integer"},
            },
            "required": ["audit_id", "status", "findings"],
            "additionalProperties": False,
        },
    },
    "/api/v2/report": {
        "method": "GET",
        "amount_atomic": "250000",
        "description": "Fetch signed settlement readiness report for a workspace",
        "input_example": {"report_id": "rep_2026_01"},
        "output_example": {"report_id": "rep_2026_01", "ready": True, "score": 100},
        "input_schema": {
            "type": "object",
            "properties": {
                "report_id": {"type": "string"},
            },
            "required": ["report_id"],
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "report_id": {"type": "string"},
                "ready": {"type": "boolean"},
                "score": {"type": "integer"},
            },
            "required": ["report_id", "ready", "score"],
            "additionalProperties": False,
        },
    },
}


def build_card_fallback() -> dict[str, str]:
    """Stripe USD card fallback kept strictly separate from USDC atomic amounts."""
    return {
        "currency": "USD",
        "amount_usd": STRIPE_AMOUNT_USD,
        "buy_url": STRIPE_BUY_URL,
        "offers_url": STRIPE_OFFERS_URL,
        "label": "Fix Pack (USD card checkout)",
    }


def build_bazaar_extension(route: str) -> dict[str, Any]:
    spec = ROUTE_PRICING[route]
    input_type = "http"
    return {
        "info": {
            "input": {
                "type": input_type,
                "method": spec["method"],
                "bodyType": "json" if spec["method"] == "POST" else "query",
                "example": spec["input_example"],
            },
            "output": {
                "example": spec["output_example"],
            },
        },
        "schema": {
            "input": spec["input_schema"],
            "output": spec["output_schema"],
        },
    }


def build_v2_payment_required_payload(route: str, resource_url: str) -> dict[str, Any]:
    spec = ROUTE_PRICING[route]
    return {
        "x402Version": 2,
        "error": "Payment Required",
        "resource": {
            "url": resource_url,
            "description": spec["description"],
            "mimeType": "application/json",
        },
        "accepts": [
            {
                "scheme": "exact",
                "network": NETWORK_V2,
                "asset": BASE_USDC_CONTRACT,
                "amount": spec["amount_atomic"],
                "payTo": TREASURY_PAY_TO,
                "maxTimeoutSeconds": 300,
                "extra": {
                    "name": "USD Coin",
                    "version": "2",
                },
            }
        ],
        "extensions": {
            "bazaar": build_bazaar_extension(route),
        },
    }


def encode_payment_required_header(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def build_v1_body(route: str, resource_url: str, error_message: str = "Payment Required") -> dict[str, Any]:
    spec = ROUTE_PRICING[route]
    return {
        "x402Version": 1,
        "error": error_message,
        "accepts": [
            {
                "scheme": "exact",
                "network": NETWORK_V1,
                "asset": BASE_USDC_CONTRACT,
                "maxAmountRequired": spec["amount_atomic"],
                "resource": resource_url,
                "description": spec["description"],
                "mimeType": "application/json",
                "payTo": TREASURY_PAY_TO,
                "maxTimeoutSeconds": 300,
                "outputSchema": {
                    "input": {
                        "type": "http",
                        "method": spec["method"],
                        "schema": spec["input_schema"],
                    },
                    "output": spec["output_schema"],
                },
                "extra": {
                    "name": "USD Coin",
                    "version": "2",
                },
            }
        ],
        "card_fallback": build_card_fallback(),
    }


def build_retry_challenge(route: str, resource_url: str, error_message: str) -> tuple[dict[str, str], dict[str, Any]]:
    """BUGGY STARTER: drops PAYMENT-REQUIRED base64 extensions.bazaar, v1 outputSchema, and card_fallback on retry."""
    headers: dict[str, str] = {}
    body: dict[str, Any] = {
        "x402Version": 1,
        "error": error_message,
        "accepts": [
            {
                "scheme": "exact",
                "network": NETWORK_V1,
                "asset": BASE_USDC_CONTRACT,
                "maxAmountRequired": ROUTE_PRICING[route]["amount_atomic"],
                "payTo": TREASURY_PAY_TO,
            }
        ],
    }
    return headers, body


def build_initial_challenge(route: str, resource_url: str) -> tuple[dict[str, str], dict[str, Any]]:
    """Build initial HTTP 402 headers and JSON body.

    BUGGY STARTER: omits extensions.bazaar.schema on GET /api/v2/report.
    """
    v2_payload = build_v2_payment_required_payload(route, resource_url)
    if route == "/api/v2/report":
        # BUG: strips schema on report route
        v2_payload["extensions"]["bazaar"].pop("schema", None)
    headers = {
        "PAYMENT-REQUIRED": encode_payment_required_header(v2_payload),
    }
    body = build_v1_body(route, resource_url)
    return headers, body

"""Currency definitions and conversion helpers for billing webhooks."""

from __future__ import annotations

from typing import Any

BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_USDC_TREASURY_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
BASE_USDC_NETWORK_V2 = "eip155:8453"
BASE_USDC_NETWORK_V1 = "base"
STRIPE_USD_FALLBACK_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
STRIPE_USD_FALLBACK_AMOUNT = "490.00"

CURRENCY_SPECS: dict[str, dict[str, Any]] = {
    "JPY": {"rail": "stripe", "decimals": 0, "scale": 1},
    "USD": {"rail": "stripe", "decimals": 2, "scale": 100},
    "USDC": {
        "rail": "base_usdc",
        "decimals": 6,
        "scale": 1_000_000,
        "network_v2": BASE_USDC_NETWORK_V2,
        "network_v1": BASE_USDC_NETWORK_V1,
        "contract": BASE_USDC_CONTRACT,
        "pay_to": BASE_USDC_TREASURY_PAY_TO,
    },
}


def normalize_currency(currency: Any) -> str:
    """Normalize currency code (starter bug: silently defaults unknown currencies to USD)."""
    if not isinstance(currency, str) or not currency.strip():
        return "USD"
    code = currency.strip().upper()
    if code not in CURRENCY_SPECS:
        return "USD"
    return code


def minor_to_major_float(amount_minor: Any, currency: str) -> float:
    """Convert minor units to major units (starter bug: divides by 100.0 for all currencies)."""
    return float(amount_minor) / 100.0


def format_major_from_float(amount_major: float, currency: str) -> str:
    """Format major float balance (starter bug: 2dp float formatting for all currencies)."""
    return f"{amount_major:.2f}"


def validate_payment_fields(payload: dict[str, Any]) -> tuple[str, int]:
    """Extract currency and amount (starter bug: coerces floats/strings and skips USDC checks)."""
    currency = normalize_currency(payload.get("currency"))
    raw_amount = payload.get("amount_minor", 0)
    amount_minor = int(float(raw_amount))
    return currency, amount_minor

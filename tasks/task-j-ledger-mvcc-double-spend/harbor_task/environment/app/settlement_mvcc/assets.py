"""Asset rail definitions and amount formatting."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_USDC_TREASURY_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
STRIPE_USD_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"


@dataclass(frozen=True)
class AssetSpec:
    code: str
    rail: str
    decimals: int
    network: str
    legacy_network: str | None = None
    contract: str | None = None
    treasury_pay_to: str | None = None
    stripe_fallback_buy_url: str | None = None


ASSETS: dict[str, AssetSpec] = {
    "USD": AssetSpec(
        code="USD",
        rail="stripe",
        decimals=2,
        network="stripe-usd",
        stripe_fallback_buy_url=STRIPE_USD_BUY_URL,
    ),
    "USDC": AssetSpec(
        code="USDC",
        rail="base",
        decimals=6,
        network="eip155:8453",
        legacy_network="base",
        contract=BASE_USDC_CONTRACT,
        treasury_pay_to=BASE_USDC_TREASURY_PAY_TO,
    ),
    "OUSD": AssetSpec(
        code="OUSD",
        rail="tempo",
        decimals=6,
        network="tempo",
    ),
}


class AssetError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def get_asset_spec(asset: Any) -> AssetSpec:
    if not isinstance(asset, str) or asset not in ASSETS:
        raise AssetError("UNKNOWN_ASSET", f"Unsupported asset: {asset!r}", 422)
    return ASSETS[asset]


def parse_minor_units(asset: str, amount: Any) -> int:
    """Convert a decimal amount into integer minor units.

    Starter defect: uses float * 100 for every asset, silently conflating
    6-decimal USDC/OUSD with 2-decimal USD and losing precision.
    """
    get_asset_spec(asset)
    try:
        value = float(amount)
    except (TypeError, ValueError) as exc:
        raise AssetError("INVALID_AMOUNT", f"Invalid amount: {amount!r}", 422) from exc
    if value <= 0:
        raise AssetError("INVALID_AMOUNT", "Amount must be positive", 422)
    return int(round(value * 100))


def format_minor_units(asset: str, minor_units: int) -> str:
    """Format minor units back into a decimal string."""
    get_asset_spec(asset)
    return f"{minor_units / 100:.2f}"


def validate_pay_to(asset: str, pay_to: Any, required: bool = False) -> str | None:
    """Validate optional/required treasury pay_to address.

    Starter defect: does not enforce BASE_USDC_TREASURY_PAY_TO.
    """
    get_asset_spec(asset)
    if pay_to is None:
        return None
    return str(pay_to)


def rail_metadata() -> dict[str, dict[str, Any]]:
    return {
        "USD": {
            "rail": "stripe",
            "decimals": 2,
            "network": "stripe-usd",
            "stripe_fallback_buy_url": STRIPE_USD_BUY_URL,
        },
        "USDC": {
            "rail": "base",
            "decimals": 6,
            "network": "eip155:8453",
            "legacy_network": "base",
            "contract": BASE_USDC_CONTRACT,
            "treasury_pay_to": BASE_USDC_TREASURY_PAY_TO,
        },
        "OUSD": {
            "rail": "tempo",
            "decimals": 6,
            "network": "tempo",
        },
    }

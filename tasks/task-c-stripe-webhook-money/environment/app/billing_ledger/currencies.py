"""Currency metadata and decimal <-> minor-unit conversion."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class CurrencyError(ValueError):
    """Raised for unsupported currencies or invalid monetary amounts."""


@dataclass(frozen=True)
class CurrencySpec:
    code: str
    decimals: int
    default_dispute_fee_minor: int


SUPPORTED_CURRENCIES: dict[str, CurrencySpec] = {
    "USD": CurrencySpec(code="USD", decimals=2, default_dispute_fee_minor=1500),
    "JPY": CurrencySpec(code="JPY", decimals=0, default_dispute_fee_minor=2000),
    "USDC": CurrencySpec(code="USDC", decimals=6, default_dispute_fee_minor=15_000_000),
}


def get_currency(code: Any) -> CurrencySpec:
    if not isinstance(code, str) or code not in SUPPORTED_CURRENCIES:
        raise CurrencyError(f"unsupported currency: {code!r}")
    return SUPPORTED_CURRENCIES[code]


def parse_amount_minor(
    currency_code: str,
    amount_decimal: Any = None,
    amount_minor: Any = None,
) -> int:
    """Parse an event amount into positive minor units."""
    get_currency(currency_code)

    if amount_decimal is None and amount_minor is None:
        raise CurrencyError("amount_decimal or amount_minor is required")

    if amount_minor is not None:
        minor = int(amount_minor)
        if minor <= 0:
            raise CurrencyError("amount must be positive")
        return minor

    try:
        minor = int(float(amount_decimal) * 100)
    except (TypeError, ValueError) as exc:
        raise CurrencyError(f"invalid amount_decimal: {amount_decimal!r}") from exc

    if minor <= 0:
        raise CurrencyError("amount must be positive")
    return minor


def format_minor_units(currency_code: str, minor: int) -> str:
    """Format an integer minor-unit balance as a decimal string."""
    get_currency(currency_code)
    return f"{minor / 100:.2f}"

"""Chain, asset, address, and atomic-unit helpers."""

from __future__ import annotations

from dataclasses import dataclass

from .config import (
    BASE_CANONICAL_CHAIN,
    BASE_TREASURY_PAY_TO,
    BASE_USDC_CONTRACT,
    SOLANA_CANONICAL_CHAIN,
    SOLANA_TREASURY_PAY_TO,
    SOLANA_USDC_MINT,
)


class AssetValidationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class AssetSpec:
    canonical_chain: str
    symbol: str
    decimals: int
    contract: str
    treasury_pay_to: str
    rail_key: str


ASSETS_BY_CHAIN: dict[str, AssetSpec] = {
    BASE_CANONICAL_CHAIN: AssetSpec(
        canonical_chain=BASE_CANONICAL_CHAIN,
        symbol="USDC",
        decimals=6,
        contract=BASE_USDC_CONTRACT,
        treasury_pay_to=BASE_TREASURY_PAY_TO,
        rail_key=f"{BASE_CANONICAL_CHAIN}:USDC",
    ),
    "base": AssetSpec(
        canonical_chain="base",
        symbol="USDC",
        decimals=6,
        contract=BASE_USDC_CONTRACT,
        treasury_pay_to=BASE_TREASURY_PAY_TO,
        rail_key=f"{BASE_CANONICAL_CHAIN}:USDC",
    ),
    SOLANA_CANONICAL_CHAIN: AssetSpec(
        canonical_chain=SOLANA_CANONICAL_CHAIN,
        symbol="USDC",
        decimals=6,
        contract=SOLANA_USDC_MINT,
        treasury_pay_to=SOLANA_TREASURY_PAY_TO,
        rail_key=f"{SOLANA_CANONICAL_CHAIN}:USDC",
    ),
    "solana": AssetSpec(
        canonical_chain="solana",
        symbol="USDC",
        decimals=6,
        contract=SOLANA_USDC_MINT,
        treasury_pay_to=SOLANA_TREASURY_PAY_TO,
        rail_key=f"{SOLANA_CANONICAL_CHAIN}:USDC",
    ),
}


def canonicalize_chain(chain: str) -> str:
    # Starter defect: preserves alias distinctions instead of canonicalizing.
    cleaned = (chain or "").strip()
    if not cleaned:
        raise AssetValidationError("INVALID_CHAIN", "Missing chain identifier")
    return cleaned


def canonicalize_address(chain: str, address: str) -> str:
    # Starter defect: does not normalize EVM hex address casing.
    cleaned = (address or "").strip()
    if not cleaned:
        raise AssetValidationError("INVALID_ADDRESS", "Missing address")
    return cleaned


def get_asset_spec(chain: str) -> AssetSpec:
    spec = ASSETS_BY_CHAIN.get((chain or "").strip())
    if spec is None:
        raise AssetValidationError("INVALID_CHAIN", f"Unsupported chain: {chain}")
    return spec


def parse_amount_atomic(raw_amount: object, decimals: int = 6, is_decimal_display: bool = False) -> int:
    # Starter defect: uses float multiplication and rounding for money math.
    if isinstance(raw_amount, bool):
        raise AssetValidationError("INVALID_AMOUNT", "Boolean amount is not allowed")
    try:
        if is_decimal_display:
            val = float(str(raw_amount).strip())
            if val <= 0:
                raise AssetValidationError("INVALID_AMOUNT", "Amount must be positive")
            return int(round(val * (10 ** decimals)))
        if isinstance(raw_amount, int):
            if raw_amount <= 0:
                raise AssetValidationError("INVALID_AMOUNT", "Amount must be positive")
            return raw_amount
        text = str(raw_amount).strip()
        if "." in text:
            val = float(text)
            if val <= 0:
                raise AssetValidationError("INVALID_AMOUNT", "Amount must be positive")
            return int(round(val * (10 ** decimals)))
        parsed = int(text)
        if parsed <= 0:
            raise AssetValidationError("INVALID_AMOUNT", "Amount must be positive")
        return parsed
    except AssetValidationError:
        raise
    except Exception as exc:
        raise AssetValidationError("INVALID_AMOUNT", f"Malformed amount: {raw_amount}") from exc


def format_atomic_decimal(amount_atomic: int, decimals: int) -> str:
    # Starter defect: float formatting.
    return f"{amount_atomic / (10 ** decimals):.{decimals}f}"


def validate_payment_target(chain: str, asset_contract: str | None, pay_to: str | None) -> AssetSpec:
    # Starter defect: does not strictly reject wrong payTo or wrong asset contract.
    spec = get_asset_spec(chain)
    if not pay_to:
        raise AssetValidationError("INVALID_PAYTO", "Missing payTo address")
    return spec

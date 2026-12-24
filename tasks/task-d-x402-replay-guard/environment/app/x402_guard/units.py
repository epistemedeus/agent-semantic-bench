"""Atomic USDC unit parsing utilities (6 decimals)."""

from __future__ import annotations

from typing import Any

MAX_UINT64 = (1 << 64) - 1


def parse_atomic_usdc(raw: Any) -> int:
    """Parse an atomic USDC amount."""
    # BUG (Defect E): Uses float() conversion, accepting floats (50000.0, 50000.9),
    # booleans, scientific notation, leading-zero strings ("050000"), negative/zero
    # values, values > uint64 max, and losing precision at 2**53 + 1.
    if raw is None:
        raise ValueError("amount is required")
    try:
        return int(float(raw))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"invalid atomic amount: {raw!r}") from exc

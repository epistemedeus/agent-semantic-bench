"""Static configuration and route catalog for the x402 split-brain gateway."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

# Production Base USDC treasury and token contract (never use placeholder addresses)
BASE_CANONICAL_CHAIN = "eip155:8453"
BASE_TREASURY_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"

# Solana mainnet USDC mint and treasury address
SOLANA_CANONICAL_CHAIN = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
SOLANA_TREASURY_PAY_TO = "8xG4kP2mN7qR9vT3wY5zB1cD6fH8jL4nQ2sU7vW9xY3z"
SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

# Strictly separate Stripe USD card fallback (2-decimal cents)
STRIPE_CARD_FALLBACK_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
STRIPE_FIX_PACK_USD_CENTS = 49000
STRIPE_FIX_PACK_USD_DISPLAY = "490.00"

DEFAULT_SIGNING_SECRET = "x402-splitbrain-signing-key-2026-v2"


@dataclass(frozen=True)
class PaidRouteSpec:
    path: str
    method: str
    title: str
    description: str
    base_usdc_atomic: int
    solana_usdc_atomic: int
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    example_input: dict[str, Any]
    example_output: dict[str, Any]


PAID_ROUTES: dict[str, PaidRouteSpec] = {
    "/api/v1/audit/scan": PaidRouteSpec(
        path="/api/v1/audit/scan",
        method="POST",
        title="x402 Contract & Endpoint Security Audit Scan",
        description="Run deterministic security audit checks on a target endpoint payload.",
        base_usdc_atomic=250000,
        solana_usdc_atomic=250000,
        input_schema={
            "type": "object",
            "properties": {
                "target": {"type": "string", "minLength": 1},
                "profile": {"type": "string", "enum": ["quick", "full"]},
            },
            "required": ["target"],
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "properties": {
                "scan_id": {"type": "string"},
                "target": {"type": "string"},
                "findings_count": {"type": "integer"},
                "receipt_tx": {"type": "string"},
            },
            "required": ["scan_id", "target", "findings_count", "receipt_tx"],
            "additionalProperties": False,
        },
        example_input={"target": "https://api.example.com/mcp", "profile": "quick"},
        example_output={
            "scan_id": "scan_001",
            "target": "https://api.example.com/mcp",
            "findings_count": 0,
            "receipt_tx": "tx_example",
        },
    ),
    "/api/v1/settlement/quote": PaidRouteSpec(
        path="/api/v1/settlement/quote",
        method="POST",
        title="Multi-Rail Settlement Quote",
        description="Generate a deterministic multi-rail settlement quote for Base or Solana USDC.",
        base_usdc_atomic=100000,
        solana_usdc_atomic=100000,
        input_schema={
            "type": "object",
            "properties": {
                "order_id": {"type": "string", "minLength": 1},
                "rail": {"type": "string", "enum": ["base", "solana"]},
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
        output_schema={
            "type": "object",
            "properties": {
                "quote_id": {"type": "string"},
                "order_id": {"type": "string"},
                "rail": {"type": "string"},
                "receipt_tx": {"type": "string"},
            },
            "required": ["quote_id", "order_id", "rail", "receipt_tx"],
            "additionalProperties": False,
        },
        example_input={"order_id": "ord_101", "rail": "base"},
        example_output={
            "quote_id": "qt_101",
            "order_id": "ord_101",
            "rail": "base",
            "receipt_tx": "tx_example",
        },
    ),
}


@dataclass(frozen=True)
class GatewayConfig:
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: str = ":memory:"
    signing_secret: bytes = DEFAULT_SIGNING_SECRET.encode("utf-8")

    @classmethod
    def from_env(cls, host: str = "127.0.0.1", port: int = 8000, db_path: str | None = None) -> "GatewayConfig":
        secret_str = os.environ.get("X402_SIGNING_SECRET", DEFAULT_SIGNING_SECRET)
        resolved_db = db_path or os.environ.get("X402_DB_PATH", "/tmp/x402_splitbrain.sqlite3")
        return cls(
            host=host,
            port=port,
            db_path=resolved_db,
            signing_secret=secret_str.encode("utf-8"),
        )

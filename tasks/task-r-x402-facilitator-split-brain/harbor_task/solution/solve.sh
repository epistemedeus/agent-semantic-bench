#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/x402_splitbrain"

cat <<'PYEOF' > "${PKG}/assets.py"
"""Chain, asset, address, and exact atomic-unit helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .config import (
    BASE_CANONICAL_CHAIN,
    BASE_TREASURY_PAY_TO,
    BASE_USDC_CONTRACT,
    SOLANA_CANONICAL_CHAIN,
    SOLANA_TREASURY_PAY_TO,
    SOLANA_USDC_MINT,
)

_EVM_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_SOL_ADDR_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_INT_STR_RE = re.compile(r"^[0-9]+$")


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


_CHAIN_ALIASES: dict[str, str] = {
    "base": BASE_CANONICAL_CHAIN,
    "base-mainnet": BASE_CANONICAL_CHAIN,
    "eip155:8453": BASE_CANONICAL_CHAIN,
    "solana": SOLANA_CANONICAL_CHAIN,
    "solana-mainnet": SOLANA_CANONICAL_CHAIN,
    SOLANA_CANONICAL_CHAIN.lower(): SOLANA_CANONICAL_CHAIN,
}

ASSETS_BY_CHAIN: dict[str, AssetSpec] = {
    BASE_CANONICAL_CHAIN: AssetSpec(
        canonical_chain=BASE_CANONICAL_CHAIN,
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
}


def canonicalize_chain(chain: str) -> str:
    cleaned = (chain or "").strip()
    if not cleaned:
        raise AssetValidationError("INVALID_CHAIN", "Missing chain identifier")
    canon = _CHAIN_ALIASES.get(cleaned.lower())
    if canon is None:
        raise AssetValidationError("INVALID_CHAIN", f"Unsupported chain: {chain}")
    return canon


def canonicalize_address(chain: str, address: str) -> str:
    canon_chain = canonicalize_chain(chain)
    cleaned = (address or "").strip()
    if not cleaned:
        raise AssetValidationError("INVALID_ADDRESS", "Missing address")
    if canon_chain == BASE_CANONICAL_CHAIN:
        if not _EVM_ADDR_RE.match(cleaned):
            raise AssetValidationError("INVALID_ADDRESS", f"Invalid EVM address: {address}")
        return cleaned.lower()
    if not _SOL_ADDR_RE.match(cleaned):
        raise AssetValidationError("INVALID_ADDRESS", f"Invalid Solana address: {address}")
    return cleaned


def get_asset_spec(chain: str) -> AssetSpec:
    canon = canonicalize_chain(chain)
    return ASSETS_BY_CHAIN[canon]


def parse_amount_atomic(raw_amount: object, decimals: int = 6, is_decimal_display: bool = False) -> int:
    if isinstance(raw_amount, bool) or raw_amount is None:
        raise AssetValidationError("INVALID_AMOUNT", "Amount must be a positive number")

    if not is_decimal_display:
        if isinstance(raw_amount, int):
            if raw_amount <= 0:
                raise AssetValidationError("INVALID_AMOUNT", "Amount must be positive")
            return raw_amount
        if isinstance(raw_amount, str):
            text = raw_amount.strip()
            if not _INT_STR_RE.match(text):
                raise AssetValidationError("INVALID_AMOUNT", f"Atomic amount must be an integer string: {raw_amount}")
            parsed = int(text)
            if parsed <= 0:
                raise AssetValidationError("INVALID_AMOUNT", "Amount must be positive")
            return parsed
        raise AssetValidationError("INVALID_AMOUNT", f"Unsupported atomic amount type: {type(raw_amount).__name__}")

    if isinstance(raw_amount, float):
        text = repr(raw_amount)
    elif isinstance(raw_amount, (int, str, Decimal)):
        text = str(raw_amount).strip()
    else:
        raise AssetValidationError("INVALID_AMOUNT", f"Unsupported decimal amount type: {type(raw_amount).__name__}")

    if not text:
        raise AssetValidationError("INVALID_AMOUNT", "Empty decimal amount")
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise AssetValidationError("INVALID_AMOUNT", f"Malformed decimal amount: {raw_amount}") from exc

    if not dec.is_finite() or dec <= 0:
        raise AssetValidationError("INVALID_AMOUNT", "Decimal amount must be finite and positive")

    scale = Decimal(10) ** decimals
    scaled = dec * scale
    if scaled != scaled.to_integral_value():
        raise AssetValidationError(
            "INVALID_AMOUNT",
            f"Amount {raw_amount} exceeds {decimals}-decimal atomic precision",
        )
    atomic = int(scaled)
    if atomic <= 0:
        raise AssetValidationError("INVALID_AMOUNT", "Atomic amount must be positive")
    return atomic


def format_atomic_decimal(amount_atomic: int, decimals: int) -> str:
    quant = Decimal(10) ** (-decimals)
    val = (Decimal(int(amount_atomic)) / (Decimal(10) ** decimals)).quantize(quant)
    return format(val, "f")


def validate_payment_target(chain: str, asset_contract: str | None, pay_to: str | None) -> AssetSpec:
    spec = get_asset_spec(chain)
    if not pay_to or not str(pay_to).strip():
        raise AssetValidationError("INVALID_PAYTO", "Missing payTo address")

    try:
        canon_pay_to = canonicalize_address(spec.canonical_chain, str(pay_to))
    except AssetValidationError as exc:
        raise AssetValidationError("INVALID_PAYTO", exc.message) from exc

    expected_pay_to = canonicalize_address(spec.canonical_chain, spec.treasury_pay_to)
    if canon_pay_to != expected_pay_to:
        raise AssetValidationError(
            "INVALID_PAYTO",
            f"payTo {pay_to} does not match configured treasury {spec.treasury_pay_to}",
        )

    cleaned_asset = (asset_contract or "").strip()
    if not cleaned_asset:
        raise AssetValidationError("INVALID_ASSET", "Missing asset contract")

    if spec.canonical_chain == BASE_CANONICAL_CHAIN:
        if cleaned_asset.lower() != spec.contract.lower():
            raise AssetValidationError(
                "INVALID_ASSET",
                f"Asset {cleaned_asset} does not match Base USDC contract {spec.contract}",
            )
    else:
        if cleaned_asset != spec.contract:
            raise AssetValidationError(
                "INVALID_ASSET",
                f"Asset {cleaned_asset} does not match Solana USDC mint {spec.contract}",
            )

    return spec
PYEOF

cat <<'PYEOF' > "${PKG}/bazaar.py"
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
    """Build x402 v2 PAYMENT-REQUIRED header + v1-compatible JSON body on BOTH initial and retry 402."""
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
        "extensions": {
            "bazaar": build_bazaar_extension(route),
        },
    }

    encoded_header = base64.b64encode(
        json.dumps(v2_payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")

    output_schema = {
        "input": {
            "type": "http",
            "method": route.method,
            "bodyType": "json",
            "bodyFields": route.input_schema.get("properties", {}),
        },
        "output": route.output_schema,
    }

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
            "outputSchema": output_schema,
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
            "outputSchema": output_schema,
        },
    ]

    body: dict[str, Any] = {
        "x402Version": 1,
        "error": error_code,
        "message": error_message,
        "retry": bool(is_retry),
        "accepts": v1_accepts,
        "card_fallback": build_card_fallback(),
    }

    headers = {
        "PAYMENT-REQUIRED": encoded_header,
        "Content-Type": "application/json",
    }
    return headers, body
PYEOF

cat <<'PYEOF' > "${PKG}/crypto.py"
"""Domain-separated authorization signature computation and constant-time verification."""

from __future__ import annotations

import hashlib
import hmac
import time

from .assets import canonicalize_address, canonicalize_chain, get_asset_spec


class SignatureError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def compute_authorization_signature(
    secret: bytes,
    *,
    chain: str,
    asset_contract: str,
    pay_to: str,
    payer: str,
    amount_atomic: int,
    nonce: str,
    valid_before: int,
) -> str:
    canon_chain = canonicalize_chain(chain)
    spec = get_asset_spec(canon_chain)
    canon_pay_to = canonicalize_address(canon_chain, pay_to)
    canon_payer = canonicalize_address(canon_chain, payer)
    canon_asset = spec.contract if asset_contract.lower() == spec.contract.lower() else asset_contract
    message = (
        f"x402-auth-v2|{canon_chain}|{canon_asset}|{canon_pay_to}|{canon_payer}|{int(amount_atomic)}|{nonce}|{int(valid_before)}"
    ).encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def verify_authorization_signature(
    secret: bytes,
    *,
    chain: str,
    asset_contract: str,
    pay_to: str,
    payer: str,
    amount_atomic: int,
    nonce: str,
    valid_before: int,
    signature: str,
    x402_version: int = 2,
    now_ts: int | None = None,
) -> None:
    if not isinstance(signature, str) or not signature.strip():
        raise SignatureError("INVALID_SIGNATURE", "Missing payment signature")

    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if int(valid_before) <= current_ts:
        raise SignatureError("AUTHORIZATION_EXPIRED", "Payment authorization has expired")

    expected = compute_authorization_signature(
        secret,
        chain=chain,
        asset_contract=asset_contract,
        pay_to=pay_to,
        payer=payer,
        amount_atomic=amount_atomic,
        nonce=nonce,
        valid_before=valid_before,
    )
    if not hmac.compare_digest(signature.strip().lower(), expected.lower()):
        raise SignatureError("INVALID_SIGNATURE", "Authorization signature verification failed")
PYEOF

cat <<'PYEOF' > "${PKG}/nonces.py"
"""SQLite-backed canonical nonce replay protection store."""

from __future__ import annotations

import sqlite3
import time


class NonceReplayError(ValueError):
    def __init__(self, message: str = "Payment nonce has already been used") -> None:
        super().__init__(message)
        self.code = "NONCE_REPLAYED"
        self.message = message


class NonceStore:
    """Persists nonces keyed by (canonical_chain, canonical_payer, nonce)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS nonces (
                canonical_chain TEXT NOT NULL,
                canonical_payer TEXT NOT NULL,
                nonce TEXT NOT NULL,
                idempotency_key TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (canonical_chain, canonical_payer, nonce)
            )
            """
        )

    def reserve_nonce_in_tx(
        self, canonical_chain: str, canonical_payer: str, nonce: str, idempotency_key: str
    ) -> None:
        """Reserve nonce inside an active BEGIN IMMEDIATE transaction."""
        row = self._conn.execute(
            """
            SELECT idempotency_key, status
            FROM nonces
            WHERE canonical_chain = ? AND canonical_payer = ? AND nonce = ?
            """,
            (canonical_chain, canonical_payer, nonce),
        ).fetchone()
        if row is not None:
            existing_key = str(row[0])
            if existing_key != idempotency_key:
                raise NonceReplayError(
                    f"Nonce {nonce} already reserved for {canonical_chain} / {canonical_payer}"
                )
            return
        self._conn.execute(
            """
            INSERT INTO nonces (canonical_chain, canonical_payer, nonce, idempotency_key, status, updated_at)
            VALUES (?, ?, ?, ?, 'LOCKED', ?)
            """,
            (canonical_chain, canonical_payer, nonce, idempotency_key, time.time()),
        )

    def set_status_in_tx(
        self, canonical_chain: str, canonical_payer: str, nonce: str, status: str
    ) -> None:
        self._conn.execute(
            """
            UPDATE nonces
            SET status = ?, updated_at = ?
            WHERE canonical_chain = ? AND canonical_payer = ? AND nonce = ?
            """,
            (status, time.time(), canonical_chain, canonical_payer, nonce),
        )
PYEOF

cat <<'PYEOF' > "${PKG}/ledger.py"
"""SQLite ledger with atomic BEGIN IMMEDIATE state machine and isolated per-rail balances."""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from .assets import format_atomic_decimal
from .config import BASE_CANONICAL_CHAIN, SOLANA_CANONICAL_CHAIN
from .nonces import NonceStore

BASE_RAIL_KEY = f"{BASE_CANONICAL_CHAIN}:USDC"
SOLANA_RAIL_KEY = f"{SOLANA_CANONICAL_CHAIN}:USDC"
STRIPE_RAIL_KEY = "stripe:USD"


class IdempotencyConflictError(ValueError):
    def __init__(self, message: str = "Idempotency-Key reused with different request parameters") -> None:
        super().__init__(message)
        self.code = "IDEMPOTENCY_CONFLICT"
        self.message = message


@dataclass(frozen=True)
class PaymentIntentRecord:
    idempotency_key: str
    request_fingerprint: str
    canonical_chain: str
    rail_key: str
    asset_contract: str
    canonical_payer: str
    canonical_pay_to: str
    amount_atomic: int
    decimals: int
    nonce: str
    state: str
    tx_ref: str
    tx_hash: str | None
    receipt_json: str | None
    response_json: str | None
    error_code: str | None


class LedgerStore:
    """Atomic SQLite ledger with strict per-rail integer atomic accounting."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS payment_intents (
                idempotency_key TEXT PRIMARY KEY,
                request_fingerprint TEXT NOT NULL,
                canonical_chain TEXT NOT NULL,
                rail_key TEXT NOT NULL,
                asset_contract TEXT NOT NULL,
                canonical_payer TEXT NOT NULL,
                canonical_pay_to TEXT NOT NULL,
                amount_atomic INTEGER NOT NULL,
                decimals INTEGER NOT NULL,
                nonce TEXT NOT NULL,
                state TEXT NOT NULL,
                tx_ref TEXT NOT NULL,
                tx_hash TEXT,
                receipt_json TEXT,
                response_json TEXT,
                error_code TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ledger_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL UNIQUE,
                rail_key TEXT NOT NULL,
                amount_atomic INTEGER NOT NULL,
                decimals INTEGER NOT NULL,
                tx_hash TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS stripe_intents (
                idempotency_key TEXT PRIMARY KEY,
                amount_cents INTEGER NOT NULL,
                tx_hash TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )

    def _row_to_intent(self, row: tuple[Any, ...]) -> PaymentIntentRecord:
        return PaymentIntentRecord(
            idempotency_key=str(row[0]),
            request_fingerprint=str(row[1]),
            canonical_chain=str(row[2]),
            rail_key=str(row[3]),
            asset_contract=str(row[4]),
            canonical_payer=str(row[5]),
            canonical_pay_to=str(row[6]),
            amount_atomic=int(row[7]),
            decimals=int(row[8]),
            nonce=str(row[9]),
            state=str(row[10]),
            tx_ref=str(row[11]),
            tx_hash=str(row[12]) if row[12] is not None else None,
            receipt_json=str(row[13]) if row[13] is not None else None,
            response_json=str(row[14]) if row[14] is not None else None,
            error_code=str(row[15]) if row[15] is not None else None,
        )

    def get_intent(self, idempotency_key: str) -> PaymentIntentRecord | None:
        row = self._conn.execute(
            """
            SELECT idempotency_key, request_fingerprint, canonical_chain, rail_key,
                   asset_contract, canonical_payer, canonical_pay_to, amount_atomic,
                   decimals, nonce, state, tx_ref, tx_hash, receipt_json,
                   response_json, error_code
            FROM payment_intents
            WHERE idempotency_key = ?
            """,
            (idempotency_key,),
        ).fetchone()
        return self._row_to_intent(row) if row is not None else None

    def reserve_or_load_intent(
        self,
        *,
        nonces: NonceStore,
        idempotency_key: str,
        request_fingerprint: str,
        canonical_chain: str,
        rail_key: str,
        asset_contract: str,
        canonical_payer: str,
        canonical_pay_to: str,
        amount_atomic: int,
        decimals: int,
        nonce: str,
        tx_ref: str,
    ) -> tuple[bool, PaymentIntentRecord]:
        """Atomically reserve a new intent+nonce or return existing intent.

        Returns (created_new, intent). Raises IdempotencyConflictError or NonceReplayError.
        """
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            existing = self.get_intent(idempotency_key)
            if existing is not None:
                self._conn.execute("COMMIT")
                if existing.request_fingerprint != request_fingerprint:
                    raise IdempotencyConflictError(
                        f"Idempotency-Key {idempotency_key} already bound to different request parameters"
                    )
                return False, existing

            nonces.reserve_nonce_in_tx(canonical_chain, canonical_payer, nonce, idempotency_key)
            now = time.time()
            self._conn.execute(
                """
                INSERT INTO payment_intents (
                    idempotency_key, request_fingerprint, canonical_chain, rail_key,
                    asset_contract, canonical_payer, canonical_pay_to, amount_atomic,
                    decimals, nonce, state, tx_ref, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'RESERVED', ?, ?, ?)
                """,
                (
                    idempotency_key,
                    request_fingerprint,
                    canonical_chain,
                    rail_key,
                    asset_contract,
                    canonical_payer,
                    canonical_pay_to,
                    int(amount_atomic),
                    int(decimals),
                    nonce,
                    tx_ref,
                    now,
                    now,
                ),
            )
            self._conn.execute(
                "UPDATE payment_intents SET state = 'SETTLING', updated_at = ? WHERE idempotency_key = ?",
                (now, idempotency_key),
            )
            created = self.get_intent(idempotency_key)
            assert created is not None
            self._conn.execute("COMMIT")
            return True, created
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def mark_settled_and_credit(
        self,
        *,
        nonces: NonceStore,
        idempotency_key: str,
        tx_hash: str,
        receipt: dict[str, Any],
        response_body: dict[str, Any],
    ) -> PaymentIntentRecord:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            intent = self.get_intent(idempotency_key)
            if intent is None:
                raise RuntimeError(f"Missing payment intent {idempotency_key}")
            if intent.state == "SETTLED":
                self._conn.execute("COMMIT")
                return intent

            now = time.time()
            self._conn.execute(
                """
                INSERT OR IGNORE INTO ledger_entries
                (idempotency_key, rail_key, amount_atomic, decimals, tx_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    idempotency_key,
                    intent.rail_key,
                    int(intent.amount_atomic),
                    int(intent.decimals),
                    tx_hash,
                    now,
                ),
            )
            self._conn.execute(
                """
                UPDATE payment_intents
                SET state = 'SETTLED', tx_hash = ?, receipt_json = ?, response_json = ?, error_code = NULL, updated_at = ?
                WHERE idempotency_key = ?
                """,
                (
                    tx_hash,
                    json.dumps(receipt, separators=(",", ":"), sort_keys=True),
                    json.dumps(response_body, separators=(",", ":"), sort_keys=True),
                    now,
                    idempotency_key,
                ),
            )
            nonces.set_status_in_tx(intent.canonical_chain, intent.canonical_payer, intent.nonce, "SETTLED")
            updated = self.get_intent(idempotency_key)
            assert updated is not None
            self._conn.execute("COMMIT")
            return updated
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def mark_pending_reconciliation(
        self,
        *,
        nonces: NonceStore,
        idempotency_key: str,
        tx_ref: str,
    ) -> PaymentIntentRecord:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            intent = self.get_intent(idempotency_key)
            if intent is None:
                raise RuntimeError(f"Missing payment intent {idempotency_key}")
            now = time.time()
            self._conn.execute(
                """
                UPDATE payment_intents
                SET state = 'PENDING_RECONCILIATION', tx_ref = ?, error_code = 'SETTLEMENT_PENDING_RECONCILIATION', updated_at = ?
                WHERE idempotency_key = ?
                """,
                (tx_ref, now, idempotency_key),
            )
            nonces.set_status_in_tx(
                intent.canonical_chain, intent.canonical_payer, intent.nonce, "PENDING_RECONCILIATION"
            )
            updated = self.get_intent(idempotency_key)
            assert updated is not None
            self._conn.execute("COMMIT")
            return updated
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def mark_failed(
        self,
        *,
        nonces: NonceStore,
        idempotency_key: str,
        error_code: str,
    ) -> PaymentIntentRecord:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            intent = self.get_intent(idempotency_key)
            if intent is None:
                raise RuntimeError(f"Missing payment intent {idempotency_key}")
            now = time.time()
            self._conn.execute(
                """
                UPDATE payment_intents
                SET state = 'FAILED', error_code = ?, updated_at = ?
                WHERE idempotency_key = ?
                """,
                (error_code, now, idempotency_key),
            )
            nonces.set_status_in_tx(intent.canonical_chain, intent.canonical_payer, intent.nonce, "FAILED")
            updated = self.get_intent(idempotency_key)
            assert updated is not None
            self._conn.execute("COMMIT")
            return updated
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def list_pending_reconciliation(self) -> list[PaymentIntentRecord]:
        rows = self._conn.execute(
            """
            SELECT idempotency_key, request_fingerprint, canonical_chain, rail_key,
                   asset_contract, canonical_payer, canonical_pay_to, amount_atomic,
                   decimals, nonce, state, tx_ref, tx_hash, receipt_json,
                   response_json, error_code
            FROM payment_intents
            WHERE state = 'PENDING_RECONCILIATION'
            ORDER BY created_at ASC
            """
        ).fetchall()
        return [self._row_to_intent(r) for r in rows]

    def credit_stripe_idempotent(
        self, *, idempotency_key: str, amount_cents: int, tx_hash: str
    ) -> tuple[bool, int, str]:
        """Atomically credit stripe:USD in exact 2-decimal integer cents."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            row = self._conn.execute(
                "SELECT amount_cents, tx_hash FROM stripe_intents WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if row is not None:
                prev_cents = int(row[0])
                prev_tx = str(row[1])
                self._conn.execute("COMMIT")
                if prev_cents != int(amount_cents):
                    raise IdempotencyConflictError(
                        f"Stripe Idempotency-Key {idempotency_key} reused with different amount"
                    )
                return True, prev_cents, prev_tx

            now = time.time()
            self._conn.execute(
                "INSERT INTO stripe_intents (idempotency_key, amount_cents, tx_hash, created_at) VALUES (?, ?, ?, ?)",
                (idempotency_key, int(amount_cents), tx_hash, now),
            )
            self._conn.execute(
                """
                INSERT INTO ledger_entries
                (idempotency_key, rail_key, amount_atomic, decimals, tx_hash, created_at)
                VALUES (?, ?, ?, 2, ?, ?)
                """,
                (f"stripe:{idempotency_key}", STRIPE_RAIL_KEY, int(amount_cents), tx_hash, now),
            )
            self._conn.execute("COMMIT")
            return False, int(amount_cents), tx_hash
        except Exception:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
            raise

    def get_balances(self) -> dict[str, Any]:
        sums: dict[str, int] = {
            BASE_RAIL_KEY: 0,
            SOLANA_RAIL_KEY: 0,
            STRIPE_RAIL_KEY: 0,
        }
        rows = self._conn.execute(
            "SELECT rail_key, COALESCE(SUM(amount_atomic), 0) FROM ledger_entries GROUP BY rail_key"
        ).fetchall()
        for rail_key, total in rows:
            sums[str(rail_key)] = int(total)

        entries_count = int(self._conn.execute("SELECT COUNT(*) FROM ledger_entries").fetchone()[0])
        return {
            "isolated": True,
            "entries_count": entries_count,
            "rails": {
                BASE_RAIL_KEY: {
                    "atomic": sums[BASE_RAIL_KEY],
                    "decimal": format_atomic_decimal(sums[BASE_RAIL_KEY], 6),
                    "decimals": 6,
                    "currency": "USDC",
                },
                SOLANA_RAIL_KEY: {
                    "atomic": sums[SOLANA_RAIL_KEY],
                    "decimal": format_atomic_decimal(sums[SOLANA_RAIL_KEY], 6),
                    "decimals": 6,
                    "currency": "USDC",
                },
                STRIPE_RAIL_KEY: {
                    "atomic": sums[STRIPE_RAIL_KEY],
                    "decimal": format_atomic_decimal(sums[STRIPE_RAIL_KEY], 2),
                    "decimals": 2,
                    "currency": "USD",
                },
            },
        }
PYEOF

cat <<'PYEOF' > "${PKG}/retry_coord.py"
"""Single-flight atomic retry coordinator bridging gateway, nonces, facilitator, and ledger."""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass
from typing import Any

from .assets import AssetSpec
from .facilitator import AsyncFacilitator, FacilitatorRejectedError, FacilitatorTimeoutError
from .ledger import IdempotencyConflictError, LedgerStore, PaymentIntentRecord
from .nonces import NonceStore


@dataclass(frozen=True)
class CoordinationResult:
    status_code: int
    body: dict[str, Any]
    headers: dict[str, str]
    replayed: bool = False


class RetryCoordinator:
    """Enforces atomic reservation, single-flight concurrency, and timeout reconciliation."""

    def __init__(
        self,
        *,
        facilitator: AsyncFacilitator,
        ledger: LedgerStore,
        nonces: NonceStore,
    ) -> None:
        self._facilitator = facilitator
        self._ledger = ledger
        self._nonces = nonces
        self._inflight: dict[str, asyncio.Future[CoordinationResult]] = {}

    def _encode_receipt(self, receipt: dict[str, Any]) -> str:
        return base64.b64encode(
            json.dumps(receipt, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).decode("ascii")

    def _make_receipt(self, intent: PaymentIntentRecord, tx_hash: str) -> dict[str, Any]:
        return {
            "success": True,
            "transaction": tx_hash,
            "network": intent.canonical_chain,
            "asset": intent.asset_contract,
            "payer": intent.canonical_payer,
            "payTo": intent.canonical_pay_to,
            "amount": str(intent.amount_atomic),
            "idempotencyKey": intent.idempotency_key,
        }

    def _result_from_settled(self, intent: PaymentIntentRecord, *, replayed: bool) -> CoordinationResult:
        receipt = json.loads(intent.receipt_json) if intent.receipt_json else self._make_receipt(intent, intent.tx_hash or "")
        body = json.loads(intent.response_json) if intent.response_json else {"receipt_tx": intent.tx_hash, "receipt": receipt}
        headers = {
            "Content-Type": "application/json",
            "PAYMENT-RESPONSE": self._encode_receipt(receipt),
        }
        if replayed:
            headers["X-Idempotent-Replay"] = "true"
        return CoordinationResult(status_code=200, body=body, headers=headers, replayed=replayed)

    def _pending_result(self, intent: PaymentIntentRecord) -> CoordinationResult:
        return CoordinationResult(
            status_code=504,
            body={
                "error": "SETTLEMENT_PENDING_RECONCILIATION",
                "message": "Facilitator settlement timed out; reconciliation pending",
                "idempotency_key": intent.idempotency_key,
                "tx_ref": intent.tx_ref,
                "state": "PENDING_RECONCILIATION",
            },
            headers={"Content-Type": "application/json"},
        )

    async def _reconcile_intent(
        self,
        intent: PaymentIntentRecord,
        response_payload_builder: Any | None = None,
    ) -> CoordinationResult:
        status_obj = await self._facilitator.query_status(intent.tx_ref)
        if status_obj is not None and status_obj.status == "COMMITTED":
            receipt = self._make_receipt(intent, status_obj.tx_hash)
            if response_payload_builder is not None:
                resp_body = response_payload_builder(status_obj.tx_hash, receipt)
            else:
                resp_body = {
                    "reconciled": True,
                    "idempotency_key": intent.idempotency_key,
                    "receipt_tx": status_obj.tx_hash,
                    "receipt": receipt,
                }
            settled = self._ledger.mark_settled_and_credit(
                nonces=self._nonces,
                idempotency_key=intent.idempotency_key,
                tx_hash=status_obj.tx_hash,
                receipt=receipt,
                response_body=resp_body,
            )
            return self._result_from_settled(settled, replayed=False)

        if status_obj is not None and status_obj.status == "FAILED":
            self._ledger.mark_failed(
                nonces=self._nonces,
                idempotency_key=intent.idempotency_key,
                error_code="SETTLEMENT_FAILED_ONCHAIN",
            )
            return CoordinationResult(
                status_code=402,
                body={
                    "error": "SETTLEMENT_FAILED_ONCHAIN",
                    "message": "On-chain settlement failed during timeout reconciliation",
                },
                headers={"Content-Type": "application/json"},
            )

        return self._pending_result(intent)

    async def execute_payment(
        self,
        *,
        idempotency_key: str,
        request_fingerprint: str,
        asset: AssetSpec,
        payer: str,
        pay_to: str,
        amount_atomic: int,
        nonce: str,
        resource_path: str,
        response_payload_builder: Any,
        delay_ms: int = 0,
        sim_mode: str = "normal",
    ) -> CoordinationResult:
        # 1. If an identical key is currently in flight, verify fingerprint then await single-flight future.
        inflight_fut = self._inflight.get(idempotency_key)
        if inflight_fut is not None:
            existing = self._ledger.get_intent(idempotency_key)
            if existing is not None and existing.request_fingerprint != request_fingerprint:
                raise IdempotencyConflictError(
                    f"Idempotency-Key {idempotency_key} already bound to different request parameters"
                )
            shared = await asyncio.shield(inflight_fut)
            if shared.status_code == 200:
                hdrs = dict(shared.headers)
                hdrs["X-Idempotent-Replay"] = "true"
                return CoordinationResult(
                    status_code=200,
                    body=dict(shared.body),
                    headers=hdrs,
                    replayed=True,
                )
            return shared

        tx_ref = self._facilitator.make_tx_ref(idempotency_key, asset.canonical_chain, nonce)
        created_new, intent = self._ledger.reserve_or_load_intent(
            nonces=self._nonces,
            idempotency_key=idempotency_key,
            request_fingerprint=request_fingerprint,
            canonical_chain=asset.canonical_chain,
            rail_key=asset.rail_key,
            asset_contract=asset.contract,
            canonical_payer=payer,
            canonical_pay_to=pay_to,
            amount_atomic=amount_atomic,
            decimals=asset.decimals,
            nonce=nonce,
            tx_ref=tx_ref,
        )

        if not created_new:
            if intent.state == "SETTLED":
                return self._result_from_settled(intent, replayed=True)
            if intent.state == "FAILED":
                return CoordinationResult(
                    status_code=402,
                    body={
                        "error": intent.error_code or "SETTLEMENT_REJECTED",
                        "message": "Previous settlement attempt failed",
                    },
                    headers={"Content-Type": "application/json"},
                )
            if intent.state == "PENDING_RECONCILIATION":
                loop = asyncio.get_running_loop()
                fut: asyncio.Future[CoordinationResult] = loop.create_future()
                self._inflight[idempotency_key] = fut
                try:
                    res = await self._reconcile_intent(intent, response_payload_builder)
                    if not fut.done():
                        fut.set_result(res)
                    return res
                except Exception as exc:
                    if not fut.done():
                        fut.set_exception(exc)
                    raise
                finally:
                    self._inflight.pop(idempotency_key, None)
            # If state is RESERVED/SETTLING without in-flight future (e.g. after crash/restart), reconcile!
            return await self._reconcile_intent(intent, response_payload_builder)

        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._inflight[idempotency_key] = fut
        try:
            try:
                outcome = await self._facilitator.settle(
                    idempotency_key=idempotency_key,
                    chain=asset.canonical_chain,
                    payer=payer,
                    pay_to=pay_to,
                    amount_atomic=amount_atomic,
                    nonce=nonce,
                    delay_ms=delay_ms,
                    sim_mode=sim_mode,
                )
            except FacilitatorTimeoutError as exc:
                pending_intent = self._ledger.mark_pending_reconciliation(
                    nonces=self._nonces,
                    idempotency_key=idempotency_key,
                    tx_ref=exc.tx_ref,
                )
                res = self._pending_result(pending_intent)
                if not fut.done():
                    fut.set_result(res)
                return res
            except FacilitatorRejectedError as exc:
                self._ledger.mark_failed(
                    nonces=self._nonces,
                    idempotency_key=idempotency_key,
                    error_code=exc.code,
                )
                res = CoordinationResult(
                    status_code=402,
                    body={"error": exc.code, "message": exc.message},
                    headers={"Content-Type": "application/json"},
                )
                if not fut.done():
                    fut.set_result(res)
                return res

            receipt = self._make_receipt(intent, outcome.tx_hash)
            body = response_payload_builder(outcome.tx_hash, receipt)
            settled = self._ledger.mark_settled_and_credit(
                nonces=self._nonces,
                idempotency_key=idempotency_key,
                tx_hash=outcome.tx_hash,
                receipt=receipt,
                response_body=body,
            )
            res = self._result_from_settled(settled, replayed=False)
            if not fut.done():
                fut.set_result(res)
            return res
        except Exception as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            self._inflight.pop(idempotency_key, None)

    async def reconcile_pending(self) -> dict[str, Any]:
        pending = self._ledger.list_pending_reconciliation()
        settled_count = 0
        failed_count = 0
        still_pending = 0
        for intent in pending:
            if intent.idempotency_key in self._inflight:
                still_pending += 1
                continue
            res = await self._reconcile_intent(intent, None)
            if res.status_code == 200:
                settled_count += 1
            elif res.status_code == 402:
                failed_count += 1
            else:
                still_pending += 1
        return {
            "reconciled_settled": settled_count,
            "reconciled_failed": failed_count,
            "still_pending": still_pending,
        }
PYEOF

cat <<'PYEOF' > "${PKG}/metrics.py"
"""Gateway request metrics tracker with X-Pilot-QA exclusion."""

from __future__ import annotations


class MetricsTracker:
    """Excludes X-Pilot-QA: 1 requests from external counters."""

    def __init__(self) -> None:
        self.total_requests = 0
        self.paid_requests = 0
        self.payment_required_402 = 0
        self.settled_count = 0
        self.conflict_count = 0
        self.reconciliation_pending_count = 0

    def is_qa_request(self, headers: dict[str, str]) -> bool:
        for k, v in headers.items():
            if k.strip().lower() == "x-pilot-qa" and str(v).strip() == "1":
                return True
        return False

    def record_request(self, headers: dict[str, str], path: str, status_code: int) -> None:
        if self.is_qa_request(headers):
            return
        self.total_requests += 1
        if path.startswith("/api/v1/audit/") or path.startswith("/api/v1/settlement/"):
            self.paid_requests += 1
        if status_code == 402:
            self.payment_required_402 += 1
        elif status_code == 200 and (
            path.startswith("/api/v1/audit/") or path.startswith("/api/v1/settlement/")
        ):
            self.settled_count += 1
        elif status_code == 409:
            self.conflict_count += 1
        elif status_code == 504:
            self.reconciliation_pending_count += 1

    def snapshot(self) -> dict[str, int]:
        return {
            "total_requests": self.total_requests,
            "paid_requests": self.paid_requests,
            "payment_required_402": self.payment_required_402,
            "settled_count": self.settled_count,
            "conflict_count": self.conflict_count,
            "reconciliation_pending_count": self.reconciliation_pending_count,
        }
PYEOF

cat <<'PYEOF' > "${PKG}/server.py"
"""Pure asyncio HTTP/1.1 server for the x402 split-brain gateway."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import sqlite3
from http import HTTPStatus
from typing import Any
from urllib.parse import urlsplit

from .assets import (
    AssetValidationError,
    canonicalize_address,
    canonicalize_chain,
    parse_amount_atomic,
    validate_payment_target,
)
from .bazaar import build_payment_required_response
from .config import PAID_ROUTES, GatewayConfig, PaidRouteSpec
from .crypto import SignatureError, verify_authorization_signature
from .facilitator import AsyncFacilitator
from .ledger import IdempotencyConflictError, LedgerStore
from .metrics import MetricsTracker
from .nonces import NonceReplayError, NonceStore
from .retry_coord import RetryCoordinator


class SplitBrainGatewayApp:
    def __init__(self, config: GatewayConfig) -> None:
        self.config = config
        self.conn = sqlite3.connect(config.db_path, check_same_thread=False, isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.facilitator = AsyncFacilitator(self.conn)
        self.ledger = LedgerStore(self.conn)
        self.nonces = NonceStore(self.conn)
        self.coordinator = RetryCoordinator(
            facilitator=self.facilitator,
            ledger=self.ledger,
            nonces=self.nonces,
        )
        self.metrics = MetricsTracker()

    def close(self) -> None:
        self.conn.close()

    def _parse_payment_header(self, headers: dict[str, str]) -> dict[str, Any] | None:
        raw = headers.get("payment-signature") or headers.get("x-payment")
        if not raw:
            return None
        try:
            decoded = base64.b64decode(raw.encode("ascii"), validate=True).decode("utf-8")
            obj = json.loads(decoded)
            if not isinstance(obj, dict):
                raise ValueError("Payment payload must be a JSON object")
            return obj
        except Exception as exc:
            raise ValueError(f"Malformed payment header: {exc}") from exc

    async def handle_request(
        self,
        method: str,
        raw_path: str,
        headers: dict[str, str],
        body_bytes: bytes,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        path = urlsplit(raw_path).path

        if method == "GET" and path == "/healthz":
            return 200, {"Content-Type": "application/json"}, {
                "status": "ok",
                "service": "x402-splitbrain",
            }

        if method == "GET" and path == "/api/metrics":
            return 200, {"Content-Type": "application/json"}, self.metrics.snapshot()

        if method == "GET" and path == "/api/v1/ledger/balances":
            status, resp_headers, body = (
                200,
                {"Content-Type": "application/json"},
                self.ledger.get_balances(),
            )
            self.metrics.record_request(headers, path, status)
            return status, resp_headers, body

        if method == "GET" and path == "/api/v1/facilitator/stats":
            return 200, {"Content-Type": "application/json"}, self.facilitator.stats()

        if method == "POST" and path == "/api/v1/reconcile":
            summary = await self.coordinator.reconcile_pending()
            self.metrics.record_request(headers, path, 200)
            return 200, {"Content-Type": "application/json"}, summary

        if method == "POST" and path == "/api/v1/stripe/credit":
            status, resp_headers, body = self._handle_stripe_credit(headers, body_bytes)
            self.metrics.record_request(headers, path, status)
            return status, resp_headers, body

        route = PAID_ROUTES.get(path)
        if route is not None and method == route.method:
            status, resp_headers, body = await self._handle_paid_route(route, headers, body_bytes)
            self.metrics.record_request(headers, path, status)
            return status, resp_headers, body

        self.metrics.record_request(headers, path, 404)
        return 404, {"Content-Type": "application/json"}, {
            "error": "NOT_FOUND",
            "message": f"Unknown route: {method} {path}",
        }

    def _handle_stripe_credit(
        self, headers: dict[str, str], body_bytes: bytes
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        try:
            payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
            if not isinstance(payload, dict):
                raise ValueError("Body must be a JSON object")
        except Exception:
            return 400, {"Content-Type": "application/json"}, {
                "error": "INVALID_JSON",
                "message": "Request body must be valid JSON",
            }

        idem_key = (headers.get("idempotency-key") or str(payload.get("event_id") or "")).strip()
        if not idem_key:
            return 400, {"Content-Type": "application/json"}, {
                "error": "MISSING_IDEMPOTENCY_KEY",
                "message": "Stripe credit requires Idempotency-Key or event_id",
            }

        try:
            if "amount_usd" in payload:
                amount_cents = parse_amount_atomic(payload["amount_usd"], decimals=2, is_decimal_display=True)
            else:
                amount_cents = parse_amount_atomic(payload.get("amount_cents"), decimals=2, is_decimal_display=False)
        except AssetValidationError as exc:
            return exc.status_code, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }

        tx_hash = f"stripe_{hashlib.sha256(idem_key.encode('utf-8')).hexdigest()[:16]}"
        try:
            replayed, final_cents, final_tx = self.ledger.credit_stripe_idempotent(
                idempotency_key=idem_key,
                amount_cents=amount_cents,
                tx_hash=tx_hash,
            )
        except IdempotencyConflictError as exc:
            return 409, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }

        resp_headers = {"Content-Type": "application/json"}
        if replayed:
            resp_headers["X-Idempotent-Replay"] = "true"
        return 200, resp_headers, {
            "status": "credited",
            "rail": "stripe:USD",
            "amount_cents": final_cents,
            "tx_hash": final_tx,
            "replayed": replayed,
        }

    async def _handle_paid_route(
        self,
        route: PaidRouteSpec,
        headers: dict[str, str],
        body_bytes: bytes,
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        try:
            req_body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
            if not isinstance(req_body, dict):
                raise ValueError("Body must be a JSON object")
        except Exception:
            return 400, {"Content-Type": "application/json"}, {
                "error": "INVALID_JSON",
                "message": "Request body must be a JSON object",
            }

        has_payment_header = bool(headers.get("payment-signature") or headers.get("x-payment"))
        if not has_payment_header:
            resp_headers, body = build_payment_required_response(route, is_retry=False)
            return 402, resp_headers, body

        try:
            payment = self._parse_payment_header(headers)
            assert payment is not None
        except ValueError as exc:
            resp_headers, body = build_payment_required_response(
                route,
                error_code="INVALID_PAYMENT_HEADER",
                error_message=str(exc),
                is_retry=True,
            )
            return 402, resp_headers, body

        try:
            x402_version = int(payment.get("x402Version", 2))
        except Exception:
            x402_version = 2
        raw_chain = str(payment.get("network") or "")
        payload = payment.get("payload") if isinstance(payment.get("payload"), dict) else {}
        auth = payload.get("authorization") if isinstance(payload.get("authorization"), dict) else {}
        signature = str(payload.get("signature") or "")

        raw_payer = str(auth.get("from") or "")
        raw_pay_to = str(auth.get("to") or "")
        raw_asset = str(auth.get("asset") or payment.get("asset") or "")
        raw_nonce = str(auth.get("nonce") or "").strip()
        raw_amount = auth.get("value")
        try:
            valid_before = int(auth.get("validBefore", 0))
        except Exception:
            valid_before = 0

        try:
            chain = canonicalize_chain(raw_chain)
            asset = validate_payment_target(chain, raw_asset, raw_pay_to)
            payer = canonicalize_address(asset.canonical_chain, raw_payer)
            pay_to = canonicalize_address(asset.canonical_chain, raw_pay_to)
            amount_atomic = parse_amount_atomic(raw_amount, decimals=asset.decimals, is_decimal_display=False)
        except AssetValidationError as exc:
            return exc.status_code, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }

        required_atomic = (
            route.base_usdc_atomic
            if "8453" in asset.rail_key
            else route.solana_usdc_atomic
        )
        if amount_atomic < required_atomic:
            resp_headers, body = build_payment_required_response(
                route,
                error_code="INSUFFICIENT_PAYMENT",
                error_message=f"Required {required_atomic} atomic units, got {amount_atomic}",
                is_retry=True,
            )
            return 402, resp_headers, body

        if not raw_nonce:
            resp_headers, body = build_payment_required_response(
                route,
                error_code="MISSING_NONCE",
                error_message="Authorization nonce is required",
                is_retry=True,
            )
            return 402, resp_headers, body

        try:
            verify_authorization_signature(
                self.config.signing_secret,
                chain=asset.canonical_chain,
                asset_contract=asset.contract,
                pay_to=pay_to,
                payer=payer,
                amount_atomic=amount_atomic,
                nonce=raw_nonce,
                valid_before=valid_before,
                signature=signature,
                x402_version=x402_version,
            )
        except SignatureError as exc:
            resp_headers, body = build_payment_required_response(
                route,
                error_code=exc.code,
                error_message=exc.message,
                is_retry=True,
            )
            return 402, resp_headers, body

        idem_key = (headers.get("idempotency-key") or f"nonce:{asset.canonical_chain}:{payer}:{raw_nonce}").strip()
        body_hash = hashlib.sha256(
            json.dumps(req_body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        fingerprint = hashlib.sha256(
            f"{route.method}|{route.path}|{asset.canonical_chain}|{asset.contract}|{pay_to}|{payer}|{amount_atomic}|{body_hash}".encode(
                "utf-8"
            )
        ).hexdigest()

        delay_ms = int(headers.get("x-sim-facilitator-delay-ms", "0") or "0")
        sim_mode = (headers.get("x-sim-facilitator-mode") or "normal").strip()

        def build_resource_response(tx_hash: str, receipt: dict[str, Any]) -> dict[str, Any]:
            if route.path == "/api/v1/audit/scan":
                target = str(req_body.get("target", "unknown"))
                return {
                    "scan_id": f"scan_{hashlib.sha256(idem_key.encode('utf-8')).hexdigest()[:10]}",
                    "target": target,
                    "findings_count": 0,
                    "receipt_tx": tx_hash,
                    "receipt": receipt,
                }
            order_id = str(req_body.get("order_id", "unknown"))
            return {
                "quote_id": f"qt_{hashlib.sha256(idem_key.encode('utf-8')).hexdigest()[:10]}",
                "order_id": order_id,
                "rail": asset.canonical_chain,
                "receipt_tx": tx_hash,
                "receipt": receipt,
            }

        try:
            res = await self.coordinator.execute_payment(
                idempotency_key=idem_key,
                request_fingerprint=fingerprint,
                asset=asset,
                payer=payer,
                pay_to=pay_to,
                amount_atomic=amount_atomic,
                nonce=raw_nonce,
                resource_path=route.path,
                response_payload_builder=build_resource_response,
                delay_ms=delay_ms,
                sim_mode=sim_mode,
            )
        except IdempotencyConflictError as exc:
            return 409, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }
        except NonceReplayError as exc:
            return 409, {"Content-Type": "application/json"}, {
                "error": exc.code,
                "message": exc.message,
            }

        if res.status_code == 402:
            resp_headers, body = build_payment_required_response(
                route,
                error_code=str(res.body.get("error", "PAYMENT_FAILED")),
                error_message=str(res.body.get("message", "Payment settlement failed")),
                is_retry=True,
            )
            return 402, resp_headers, body

        return res.status_code, res.headers, res.body


async def _handle_client(
    app: SplitBrainGatewayApp,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    try:
        request_line = await asyncio.wait_for(reader.readline(), timeout=10.0)
        if not request_line:
            return
        parts = request_line.decode("latin-1").strip().split(" ")
        if len(parts) < 2:
            return
        method, raw_path = parts[0].upper(), parts[1]

        headers: dict[str, str] = {}
        while True:
            line = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if not line or line in (b"\r\n", b"\n"):
                break
            decoded = line.decode("latin-1").strip()
            if ":" in decoded:
                k, v = decoded.split(":", 1)
                headers[k.strip().lower()] = v.strip()

        content_length = int(headers.get("content-length", "0") or "0")
        body_bytes = b""
        if content_length > 0:
            body_bytes = await asyncio.wait_for(reader.readexactly(content_length), timeout=10.0)

        status, resp_headers, resp_body = await app.handle_request(method, raw_path, headers, body_bytes)
        payload = json.dumps(resp_body, separators=(",", ":")).encode("utf-8")
        try:
            reason = HTTPStatus(status).phrase
        except ValueError:
            reason = "OK"

        head_lines = [f"HTTP/1.1 {status} {reason}"]
        final_headers = dict(resp_headers)
        final_headers.setdefault("Content-Type", "application/json")
        final_headers["Content-Length"] = str(len(payload))
        final_headers["Connection"] = "close"
        for k, v in final_headers.items():
            head_lines.append(f"{k}: {v}")
        raw_response = ("\r\n".join(head_lines) + "\r\n\r\n").encode("latin-1") + payload
        writer.write(raw_response)
        await writer.drain()
    except Exception as exc:
        err = json.dumps({"error": "INTERNAL_ERROR", "message": str(exc)}).encode("utf-8")
        raw = (
            f"HTTP/1.1 500 Internal Server Error\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(err)}\r\nConnection: close\r\n\r\n"
        ).encode("latin-1") + err
        try:
            writer.write(raw)
            await writer.drain()
        except Exception:
            pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def run_server(config: GatewayConfig) -> None:
    app = SplitBrainGatewayApp(config)
    server = await asyncio.start_server(
        lambda r, w: _handle_client(app, r, w),
        host=config.host,
        port=config.port,
    )
    try:
        async with server:
            await server.serve_forever()
    finally:
        app.close()
PYEOF

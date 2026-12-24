#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/settlement_mvcc"

cat > "${PKG}/assets.py" <<'PY'
"""Asset rail definitions, exact Decimal minor-unit parsing, and treasury validation."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Any


BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_USDC_TREASURY_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
STRIPE_USD_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"

_DECIMAL_STR_RE = re.compile(r"^[0-9]+(?:\.([0-9]+))?$")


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


def parse_minor_units(asset: Any, amount: Any) -> int:
    """Parse a positive exact decimal string or integer into integer minor units."""
    spec = get_asset_spec(asset)
    if isinstance(amount, bool) or amount is None or isinstance(amount, float):
        raise AssetError("INVALID_AMOUNT", f"Amount must be a decimal string or integer: {amount!r}", 422)

    if isinstance(amount, int):
        if amount <= 0:
            raise AssetError("INVALID_AMOUNT", "Amount must be positive", 422)
        return amount * (10 ** spec.decimals)

    if not isinstance(amount, str):
        raise AssetError("INVALID_AMOUNT", f"Unsupported amount type: {type(amount).__name__}", 422)

    match = _DECIMAL_STR_RE.match(amount)
    if not match:
        raise AssetError("INVALID_AMOUNT", f"Invalid decimal amount string: {amount!r}", 422)

    frac = match.group(1) or ""
    if len(frac) > spec.decimals:
        raise AssetError(
            "INVALID_PRECISION",
            f"Asset {spec.code} supports at most {spec.decimals} decimal places, got {len(frac)}",
            422,
        )

    try:
        dec = Decimal(amount)
    except InvalidOperation as exc:
        raise AssetError("INVALID_AMOUNT", f"Malformed decimal amount: {amount!r}", 422) from exc

    scale = Decimal(10) ** spec.decimals
    minor = int((dec * scale).to_integral_exact())
    if minor <= 0:
        raise AssetError("INVALID_AMOUNT", "Amount must be strictly positive", 422)
    return minor


def format_minor_units(asset: str, minor_units: int) -> str:
    """Format integer minor units with exact fixed-point asset decimals."""
    spec = get_asset_spec(asset)
    scale = Decimal(10) ** spec.decimals
    quant = Decimal(1) / scale
    val = (Decimal(minor_units) / scale).quantize(quant)
    return f"{val:.{spec.decimals}f}"


def validate_pay_to(asset: Any, pay_to: Any, required: bool = False) -> str | None:
    """Validate Base USDC treasury payTo address."""
    spec = get_asset_spec(asset)
    if spec.code == "USDC":
        if required or pay_to is not None:
            if not isinstance(pay_to, str) or pay_to != BASE_USDC_TREASURY_PAY_TO:
                raise AssetError(
                    "INVALID_PAYTO",
                    f"USDC pay_to must equal canonical Base treasury {BASE_USDC_TREASURY_PAY_TO}",
                    422,
                )
            return pay_to
        return None
    if pay_to is None:
        return None
    if not isinstance(pay_to, str) or not pay_to.strip():
        raise AssetError("INVALID_PAYTO", "pay_to must be a non-empty string when provided", 422)
    return pay_to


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
PY

cat > "${PKG}/db.py" <<'PY'
"""SQLite MVCC persistence layer with strict (account_id, asset) isolation."""

from __future__ import annotations

import sqlite3
from pathlib import Path


def open_connection(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(
        str(db_path),
        timeout=30.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str | Path) -> None:
    conn = open_connection(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS account_balances (
                account_id TEXT NOT NULL,
                asset TEXT NOT NULL,
                balance_minor INTEGER NOT NULL DEFAULT 0 CHECK (balance_minor >= 0),
                version INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (account_id, asset)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS idempotency_records (
                idempotency_key TEXT PRIMARY KEY,
                request_hash TEXT NOT NULL,
                status_code INTEGER NOT NULL,
                response_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ledger_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_type TEXT NOT NULL,
                account_id TEXT NOT NULL,
                asset TEXT NOT NULL,
                delta_minor INTEGER NOT NULL,
                reference_id TEXT NOT NULL
            )
            """
        )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
PY

cat > "${PKG}/idempotency.py" <<'PY'
"""Canonical request hashing and atomic idempotency enforcement."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused with a different request payload."""


def compute_request_hash(operation: str, payload: dict[str, Any]) -> str:
    clean = {k: v for k, v in payload.items() if k != "idempotency_key"}
    canonical = json.dumps({"operation": operation, "payload": clean}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def lookup_idempotency(
    conn: sqlite3.Connection,
    idempotency_key: str | None,
    request_hash: str,
) -> tuple[int, dict[str, Any]] | None:
    if not idempotency_key:
        return None
    row = conn.execute(
        "SELECT request_hash, status_code, response_json FROM idempotency_records WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    if row is None:
        return None
    if row["request_hash"] != request_hash:
        raise IdempotencyConflictError(
            f"Idempotency-Key {idempotency_key!r} was already used with a different request payload"
        )
    body = json.loads(row["response_json"])
    body["replayed"] = True
    return int(row["status_code"]), body


def save_idempotency(
    conn: sqlite3.Connection,
    idempotency_key: str | None,
    request_hash: str,
    status_code: int,
    body: dict[str, Any],
) -> None:
    if not idempotency_key:
        return
    conn.execute(
        "INSERT INTO idempotency_records (idempotency_key, request_hash, status_code, response_json) VALUES (?, ?, ?, ?)",
        (idempotency_key, request_hash, status_code, json.dumps(body, sort_keys=True)),
    )
PY

cat > "${PKG}/settlement.py" <<'PY'
"""Atomic MVCC settlement, deposit, payout, and all-or-nothing batch execution."""

from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .assets import (
    AssetError,
    format_minor_units,
    get_asset_spec,
    parse_minor_units,
    rail_metadata,
    validate_pay_to,
)
from .db import open_connection
from .idempotency import (
    IdempotencyConflictError,
    compute_request_hash,
    lookup_idempotency,
    save_idempotency,
)


class SettlementError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        item_index: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.item_index = item_index

    def to_body(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.item_index is not None:
            err["item_index"] = self.item_index
        return {"error": err}


class SettlementService:
    """Serialized MVCC multi-rail settlement service with strict asset isolation."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._write_lock = threading.RLock()

    def _begin_immediate(self, conn: sqlite3.Connection) -> None:
        for attempt in range(40):
            try:
                conn.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                    time.sleep(0.005 * (attempt + 1))
                    continue
                raise
        raise SettlementError("DATABASE_BUSY", "Unable to acquire write transaction lock", 503)

    def _read_asset_row(self, conn: sqlite3.Connection, account_id: str, asset: str) -> tuple[int, int]:
        row = conn.execute(
            "SELECT balance_minor, version FROM account_balances WHERE account_id = ? AND asset = ?",
            (account_id, asset),
        ).fetchone()
        if row is None:
            return 0, 0
        return int(row["balance_minor"]), int(row["version"])

    def _credit_asset(self, conn: sqlite3.Connection, account_id: str, asset: str, amount_minor: int) -> tuple[int, int]:
        cur_bal, cur_ver = self._read_asset_row(conn, account_id, asset)
        if cur_ver == 0:
            conn.execute(
                "INSERT INTO account_balances (account_id, asset, balance_minor, version) VALUES (?, ?, ?, 1)",
                (account_id, asset, amount_minor),
            )
            return amount_minor, 1
        cur = conn.execute(
            "UPDATE account_balances SET balance_minor = balance_minor + ?, version = version + 1 "
            "WHERE account_id = ? AND asset = ? AND version = ?",
            (amount_minor, account_id, asset, cur_ver),
        )
        if cur.rowcount != 1:
            raise SettlementError("MVCC_CONFLICT", "Concurrent version conflict on credit", 409)
        return cur_bal + amount_minor, cur_ver + 1

    def _debit_asset(
        self,
        conn: sqlite3.Connection,
        account_id: str,
        asset: str,
        amount_minor: int,
        item_index: int | None = None,
    ) -> tuple[int, int]:
        cur_bal, cur_ver = self._read_asset_row(conn, account_id, asset)
        if cur_bal < amount_minor:
            raise SettlementError(
                "INSUFFICIENT_FUNDS",
                f"Insufficient {asset} balance for account {account_id}",
                409,
                item_index=item_index,
            )
        cur = conn.execute(
            "UPDATE account_balances SET balance_minor = balance_minor - ?, version = version + 1 "
            "WHERE account_id = ? AND asset = ? AND version = ? AND balance_minor >= ?",
            (amount_minor, account_id, asset, cur_ver, amount_minor),
        )
        if cur.rowcount != 1:
            raise SettlementError(
                "INSUFFICIENT_FUNDS",
                f"Concurrent debit conflict or insufficient {asset} balance",
                409,
                item_index=item_index,
            )
        return cur_bal - amount_minor, cur_ver + 1

    def get_account_balances(self, account_id: str) -> dict[str, Any]:
        conn = open_connection(self.db_path)
        try:
            meta = rail_metadata()
            balances: dict[str, Any] = {}
            for code in ("USD", "USDC", "OUSD"):
                bal_minor, ver = self._read_asset_row(conn, account_id, code)
                entry = dict(meta[code])
                entry["minor_units"] = bal_minor
                entry["formatted"] = format_minor_units(code, bal_minor)
                entry["version"] = ver
                balances[code] = entry
            return {"account_id": account_id, "balances": balances}
        finally:
            conn.close()

    def _apply_settlement_item(
        self,
        conn: sqlite3.Connection,
        payload: dict[str, Any],
        item_index: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise SettlementError("INVALID_REQUEST", "Settlement item must be an object", 422, item_index=item_index)
        src = payload.get("source_account_id")
        dst = payload.get("destination_account_id")
        asset = payload.get("asset")
        dst_asset = payload.get("destination_asset")
        amount = payload.get("amount")
        pay_to = payload.get("pay_to")

        if not src or not dst or not isinstance(src, str) or not isinstance(dst, str):
            raise SettlementError(
                "INVALID_REQUEST",
                "source_account_id and destination_account_id are required",
                422,
                item_index=item_index,
            )
        if src == dst:
            raise SettlementError(
                "INVALID_REQUEST",
                "source_account_id and destination_account_id must differ",
                422,
                item_index=item_index,
            )

        try:
            spec = get_asset_spec(asset)
            if dst_asset is not None:
                get_asset_spec(dst_asset)
                if dst_asset != spec.code:
                    raise AssetError(
                        "ASSET_MISMATCH",
                        f"Cross-asset settlement forbidden: {spec.code} -> {dst_asset}",
                        422,
                    )
            amount_minor = parse_minor_units(spec.code, amount)
            require_pay_to = spec.code == "USDC" and (dst == "treasury" or pay_to is not None)
            validated_pay_to = validate_pay_to(spec.code, pay_to, required=require_pay_to)
        except AssetError as exc:
            raise SettlementError(exc.code, exc.message, exc.status_code, item_index=item_index) from exc

        new_src, src_ver = self._debit_asset(conn, src, spec.code, amount_minor, item_index=item_index)
        new_dst, dst_ver = self._credit_asset(conn, dst, spec.code, amount_minor)
        settlement_id = f"stl_{uuid.uuid4().hex[:12]}"
        conn.execute(
            "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
            ("settlement_debit", src, spec.code, -amount_minor, settlement_id),
        )
        conn.execute(
            "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
            ("settlement_credit", dst, spec.code, amount_minor, settlement_id),
        )
        result: dict[str, Any] = {
            "status": "settled",
            "settlement_id": settlement_id,
            "source_account_id": src,
            "destination_account_id": dst,
            "asset": spec.code,
            "amount_minor": amount_minor,
            "source_balance_minor": new_src,
            "destination_balance_minor": new_dst,
            "source_version": src_ver,
            "destination_version": dst_ver,
            "replayed": False,
        }
        if validated_pay_to is not None:
            result["pay_to"] = validated_pay_to
        return result

    def create_deposit(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        req_hash = compute_request_hash("deposit", payload)
        with self._write_lock:
            conn = open_connection(self.db_path)
            try:
                self._begin_immediate(conn)
                try:
                    cached = lookup_idempotency(conn, idempotency_key, req_hash)
                    if cached is not None:
                        conn.execute("ROLLBACK")
                        return cached
                except IdempotencyConflictError as exc:
                    conn.execute("ROLLBACK")
                    raise SettlementError("IDEMPOTENCY_CONFLICT", str(exc), 409) from exc

                account_id = payload.get("account_id")
                asset = payload.get("asset")
                amount = payload.get("amount")
                if not account_id or not isinstance(account_id, str):
                    raise SettlementError("INVALID_REQUEST", "account_id is required", 422)
                try:
                    spec = get_asset_spec(asset)
                    amount_minor = parse_minor_units(spec.code, amount)
                except AssetError as exc:
                    raise SettlementError(exc.code, exc.message, exc.status_code) from exc

                new_bal, new_ver = self._credit_asset(conn, account_id, spec.code, amount_minor)
                deposit_id = f"dep_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
                    ("deposit", account_id, spec.code, amount_minor, deposit_id),
                )
                body = {
                    "status": "settled",
                    "deposit_id": deposit_id,
                    "account_id": account_id,
                    "asset": spec.code,
                    "amount_minor": amount_minor,
                    "balance_minor": new_bal,
                    "version": new_ver,
                    "replayed": False,
                }
                save_idempotency(conn, idempotency_key, req_hash, 200, body)
                conn.execute("COMMIT")
                return 200, body
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def create_settlement(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        req_hash = compute_request_hash("settlement", payload)
        with self._write_lock:
            conn = open_connection(self.db_path)
            try:
                self._begin_immediate(conn)
                try:
                    cached = lookup_idempotency(conn, idempotency_key, req_hash)
                    if cached is not None:
                        conn.execute("ROLLBACK")
                        return cached
                except IdempotencyConflictError as exc:
                    conn.execute("ROLLBACK")
                    raise SettlementError("IDEMPOTENCY_CONFLICT", str(exc), 409) from exc

                body = self._apply_settlement_item(conn, payload, item_index=None)
                save_idempotency(conn, idempotency_key, req_hash, 200, body)
                conn.execute("COMMIT")
                return 200, body
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def create_payout(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        req_hash = compute_request_hash("payout", payload)
        with self._write_lock:
            conn = open_connection(self.db_path)
            try:
                self._begin_immediate(conn)
                try:
                    cached = lookup_idempotency(conn, idempotency_key, req_hash)
                    if cached is not None:
                        conn.execute("ROLLBACK")
                        return cached
                except IdempotencyConflictError as exc:
                    conn.execute("ROLLBACK")
                    raise SettlementError("IDEMPOTENCY_CONFLICT", str(exc), 409) from exc

                account_id = payload.get("account_id")
                asset = payload.get("asset")
                amount = payload.get("amount")
                pay_to = payload.get("pay_to")
                if not account_id or not isinstance(account_id, str):
                    raise SettlementError("INVALID_REQUEST", "account_id is required", 422)
                try:
                    spec = get_asset_spec(asset)
                    amount_minor = parse_minor_units(spec.code, amount)
                    validated_pay_to = validate_pay_to(spec.code, pay_to, required=(spec.code == "USDC"))
                except AssetError as exc:
                    raise SettlementError(exc.code, exc.message, exc.status_code) from exc

                new_bal, new_ver = self._debit_asset(conn, account_id, spec.code, amount_minor)
                payout_id = f"pay_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
                    ("payout", account_id, spec.code, -amount_minor, payout_id),
                )
                body = {
                    "status": "settled",
                    "payout_id": payout_id,
                    "account_id": account_id,
                    "asset": spec.code,
                    "amount_minor": amount_minor,
                    "balance_minor": new_bal,
                    "version": new_ver,
                    "pay_to": validated_pay_to,
                    "replayed": False,
                }
                save_idempotency(conn, idempotency_key, req_hash, 200, body)
                conn.execute("COMMIT")
                return 200, body
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def create_batch_settlement(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        req_hash = compute_request_hash("batch_settlement", payload)
        with self._write_lock:
            conn = open_connection(self.db_path)
            try:
                self._begin_immediate(conn)
                try:
                    cached = lookup_idempotency(conn, idempotency_key, req_hash)
                    if cached is not None:
                        conn.execute("ROLLBACK")
                        return cached
                except IdempotencyConflictError as exc:
                    conn.execute("ROLLBACK")
                    raise SettlementError("IDEMPOTENCY_CONFLICT", str(exc), 409) from exc

                items = payload.get("items")
                if not isinstance(items, list) or not items:
                    raise SettlementError("INVALID_REQUEST", "items must be a non-empty list", 422)

                committed: list[dict[str, Any]] = []
                for idx, item in enumerate(items):
                    committed.append(self._apply_settlement_item(conn, item, item_index=idx))

                body = {
                    "status": "settled",
                    "batch_id": f"bat_{uuid.uuid4().hex[:12]}",
                    "committed": committed,
                    "errors": [],
                    "replayed": False,
                }
                save_idempotency(conn, idempotency_key, req_hash, 200, body)
                conn.execute("COMMIT")
                return 200, body
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
PY

cat > "${PKG}/metrics.py" <<'PY'
"""Thread-safe metrics tracker excluding X-Pilot-QA: 1 traffic."""

from __future__ import annotations

import threading


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._external_requests = 0
        self._settlements_committed = 0
        self._payouts_committed = 0
        self._batches_committed = 0
        self._errors_returned = 0

    def record_request(self, *, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._external_requests += 1

    def record_settlement(self, *, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._settlements_committed += 1

    def record_payout(self, *, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._payouts_committed += 1

    def record_batch(self, *, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._batches_committed += 1

    def record_error(self, *, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self._errors_returned += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "external_requests": self._external_requests,
                "settlements_committed": self._settlements_committed,
                "payouts_committed": self._payouts_committed,
                "batches_committed": self._batches_committed,
                "errors_returned": self._errors_returned,
            }
PY

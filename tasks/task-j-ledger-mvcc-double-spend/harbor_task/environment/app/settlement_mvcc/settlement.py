"""Settlement, deposit, payout, and batch execution logic."""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from .assets import (
    ASSETS,
    AssetError,
    format_minor_units,
    get_asset_spec,
    parse_minor_units,
    rail_metadata,
    validate_pay_to,
)
from .db import open_connection
from .idempotency import lookup_idempotency, save_idempotency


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
    """Multi-rail settlement service (starter with coupled MVCC and asset defects)."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    def _get_balance(self, conn: Any, account_id: str) -> int:
        row = conn.execute(
            "SELECT balance FROM accounts WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        return int(row["balance"]) if row else 0

    def _set_balance(self, conn: Any, account_id: str, new_balance: int) -> None:
        conn.execute(
            "INSERT INTO accounts (account_id, balance) VALUES (?, ?) "
            "ON CONFLICT(account_id) DO UPDATE SET balance = excluded.balance",
            (account_id, new_balance),
        )

    def get_account_balances(self, account_id: str) -> dict[str, Any]:
        conn = open_connection(self.db_path)
        try:
            shared_bal = self._get_balance(conn, account_id)
            meta = rail_metadata()
            balances: dict[str, Any] = {}
            for code in ("USD", "USDC", "OUSD"):
                entry = dict(meta[code])
                entry["minor_units"] = shared_bal
                entry["formatted"] = format_minor_units(code, shared_bal)
                entry["version"] = 1
                balances[code] = entry
            return {"account_id": account_id, "balances": balances}
        finally:
            conn.close()

    def create_deposit(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        account_id = payload.get("account_id")
        asset = payload.get("asset")
        amount = payload.get("amount")
        if not account_id or not isinstance(account_id, str):
            raise SettlementError("INVALID_REQUEST", "account_id is required", 422)
        try:
            amount_minor = parse_minor_units(asset, amount)
        except AssetError as exc:
            raise SettlementError(exc.code, exc.message, exc.status_code) from exc

        conn = open_connection(self.db_path)
        try:
            cached = lookup_idempotency(conn, idempotency_key)
            if cached is not None:
                return cached

            current = self._get_balance(conn, account_id)
            time.sleep(0.02)
            new_balance = current + amount_minor
            deposit_id = f"dep_{uuid.uuid4().hex[:12]}"
            self._set_balance(conn, account_id, new_balance)
            conn.execute(
                "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
                ("deposit", account_id, asset, amount_minor, deposit_id),
            )
            body = {
                "status": "settled",
                "deposit_id": deposit_id,
                "account_id": account_id,
                "asset": asset,
                "amount_minor": amount_minor,
                "balance_minor": new_balance,
                "version": 1,
                "replayed": False,
            }
            save_idempotency(conn, idempotency_key, 200, body)
            conn.commit()
            return 200, body
        finally:
            conn.close()

    def create_settlement(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        src = payload.get("source_account_id")
        dst = payload.get("destination_account_id")
        asset = payload.get("asset")
        amount = payload.get("amount")
        pay_to = payload.get("pay_to")
        if not src or not dst or not isinstance(src, str) or not isinstance(dst, str):
            raise SettlementError("INVALID_REQUEST", "source_account_id and destination_account_id are required", 422)
        try:
            get_asset_spec(asset)
            amount_minor = parse_minor_units(asset, amount)
            validate_pay_to(asset, pay_to, required=False)
        except AssetError as exc:
            raise SettlementError(exc.code, exc.message, exc.status_code) from exc

        conn = open_connection(self.db_path)
        try:
            cached = lookup_idempotency(conn, idempotency_key)
            if cached is not None:
                return cached

            src_bal = self._get_balance(conn, src)
            if src_bal < amount_minor:
                raise SettlementError("INSUFFICIENT_FUNDS", "Insufficient source balance", 409)

            # Yield before writing: exposes concurrent double-spend and idempotency races.
            time.sleep(0.03)

            dst_bal = self._get_balance(conn, dst)
            new_src = src_bal - amount_minor
            new_dst = dst_bal + amount_minor
            settlement_id = f"stl_{uuid.uuid4().hex[:12]}"
            self._set_balance(conn, src, new_src)
            self._set_balance(conn, dst, new_dst)
            conn.execute(
                "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
                ("settlement_debit", src, asset, -amount_minor, settlement_id),
            )
            conn.execute(
                "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
                ("settlement_credit", dst, asset, amount_minor, settlement_id),
            )
            body = {
                "status": "settled",
                "settlement_id": settlement_id,
                "source_account_id": src,
                "destination_account_id": dst,
                "asset": asset,
                "amount_minor": amount_minor,
                "source_balance_minor": new_src,
                "destination_balance_minor": new_dst,
                "replayed": False,
            }
            save_idempotency(conn, idempotency_key, 200, body)
            conn.commit()
            return 200, body
        finally:
            conn.close()

    def create_payout(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        account_id = payload.get("account_id")
        asset = payload.get("asset")
        amount = payload.get("amount")
        pay_to = payload.get("pay_to")
        if not account_id or not isinstance(account_id, str):
            raise SettlementError("INVALID_REQUEST", "account_id is required", 422)
        try:
            get_asset_spec(asset)
            amount_minor = parse_minor_units(asset, amount)
            validate_pay_to(asset, pay_to, required=False)
        except AssetError as exc:
            raise SettlementError(exc.code, exc.message, exc.status_code) from exc

        conn = open_connection(self.db_path)
        try:
            cached = lookup_idempotency(conn, idempotency_key)
            if cached is not None:
                return cached

            bal = self._get_balance(conn, account_id)
            if bal < amount_minor:
                raise SettlementError("INSUFFICIENT_FUNDS", "Insufficient balance for payout", 409)

            time.sleep(0.03)

            new_bal = bal - amount_minor
            payout_id = f"pay_{uuid.uuid4().hex[:12]}"
            self._set_balance(conn, account_id, new_bal)
            conn.execute(
                "INSERT INTO ledger_entries (entry_type, account_id, asset, delta_minor, reference_id) VALUES (?, ?, ?, ?, ?)",
                ("payout", account_id, asset, -amount_minor, payout_id),
            )
            body = {
                "status": "settled",
                "payout_id": payout_id,
                "account_id": account_id,
                "asset": asset,
                "amount_minor": amount_minor,
                "balance_minor": new_bal,
                "pay_to": pay_to,
                "replayed": False,
            }
            save_idempotency(conn, idempotency_key, 200, body)
            conn.commit()
            return 200, body
        finally:
            conn.close()

    def create_batch_settlement(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Execute a batch of settlement items.

        Starter defect: commits each item independently, catches failures, and
        returns HTTP 200 with partial committed state.
        """
        items = payload.get("items")
        if not isinstance(items, list) or not items:
            raise SettlementError("INVALID_REQUEST", "items must be a non-empty list", 422)

        committed: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for idx, item in enumerate(items):
            try:
                _, res = self.create_settlement(item, idempotency_key=None)
                committed.append(res)
            except Exception as exc:  # noqa: BLE001
                errors.append({"item_index": idx, "message": str(exc)})

        return 200, {
            "status": "partial" if errors else "settled",
            "batch_id": f"bat_{uuid.uuid4().hex[:12]}",
            "committed": committed,
            "errors": errors,
            "replayed": False,
        }

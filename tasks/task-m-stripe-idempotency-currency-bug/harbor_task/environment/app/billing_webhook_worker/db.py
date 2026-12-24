"""SQLite ledger storage for the billing webhook worker."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any


class BillingStore:
    """Starter store with single blended float balance and non-atomic operations."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY,
                    balance_major REAL NOT NULL DEFAULT 0.0
                );
                CREATE TABLE IF NOT EXISTS processed_events (
                    event_id TEXT PRIMARY KEY,
                    account_id TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    amount_major REAL NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()

    def get_blended_balance(self, account_id: str) -> float:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT balance_major FROM accounts WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            return float(row["balance_major"]) if row else 0.0
        finally:
            conn.close()

    def has_event(self, event_id: str) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM processed_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            return row is not None
        finally:
            conn.close()

    def record_blended_delta(
        self,
        event_id: str,
        account_id: str,
        currency: str,
        delta_major: float,
    ) -> float:
        conn = self._connect()
        try:
            current = self.get_blended_balance(account_id)
            new_balance = current + delta_major
            conn.execute(
                """
                INSERT INTO accounts (account_id, balance_major)
                VALUES (?, ?)
                ON CONFLICT(account_id) DO UPDATE SET balance_major = excluded.balance_major
                """,
                (account_id, new_balance),
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO processed_events (event_id, account_id, currency, amount_major)
                VALUES (?, ?, ?, ?)
                """,
                (event_id, account_id, currency, delta_major),
            )
            conn.commit()
            return new_balance
        finally:
            conn.close()

    def get_account_balances(self, account_id: str) -> dict[str, Any]:
        """Starter bug: exposes the single blended float balance across currency keys."""
        blended = self.get_blended_balance(account_id)
        cents_approx = int(round(blended * 100))
        return {
            "account_id": account_id,
            "balances": {
                "JPY": {
                    "currency": "JPY",
                    "decimals": 0,
                    "amount_minor": cents_approx,
                    "amount_major": f"{blended:.2f}",
                },
                "USD": {
                    "currency": "USD",
                    "decimals": 2,
                    "amount_minor": cents_approx,
                    "amount_major": f"{blended:.2f}",
                },
                "USDC": {
                    "currency": "USDC",
                    "decimals": 6,
                    "amount_minor": cents_approx,
                    "amount_major": f"{blended:.2f}",
                },
            },
        }

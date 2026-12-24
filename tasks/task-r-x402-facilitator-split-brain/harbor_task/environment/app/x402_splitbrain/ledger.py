"""SQLite ledger for payment intents and rail balances."""

from __future__ import annotations

import sqlite3
import time
from typing import Any


class LedgerStore:
    """Starter defect: blended REAL float balance across all assets and non-atomic updates."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS ledger_blended (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                balance REAL NOT NULL
            );
            INSERT OR IGNORE INTO ledger_blended (id, balance) VALUES (1, 0.0);

            CREATE TABLE IF NOT EXISTS ledger_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL,
                rail_key TEXT NOT NULL,
                amount_atomic INTEGER NOT NULL,
                decimals INTEGER NOT NULL,
                tx_hash TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            """
        )
        self._conn.commit()

    def credit(
        self,
        *,
        idempotency_key: str,
        rail_key: str,
        amount_atomic: int,
        decimals: int,
        tx_hash: str,
    ) -> None:
        # Starter defect: blends Base USDC, Solana USDC, and Stripe USD into one float balance
        # and does not enforce UNIQUE(idempotency_key) so concurrent retries double-credit!
        row = self._conn.execute("SELECT balance FROM ledger_blended WHERE id = 1").fetchone()
        current = float(row[0]) if row else 0.0
        added = float(amount_atomic) / (10 ** decimals)
        self._conn.execute(
            "UPDATE ledger_blended SET balance = ? WHERE id = 1",
            (round(current + added, 2),),
        )
        self._conn.execute(
            """
            INSERT INTO ledger_entries (idempotency_key, rail_key, amount_atomic, decimals, tx_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (idempotency_key, rail_key, int(amount_atomic), int(decimals), tx_hash, time.time()),
        )
        self._conn.commit()

    def get_balances(self) -> dict[str, Any]:
        row = self._conn.execute("SELECT balance FROM ledger_blended WHERE id = 1").fetchone()
        blended = float(row[0]) if row else 0.0
        entries_count = int(self._conn.execute("SELECT COUNT(*) FROM ledger_entries").fetchone()[0])
        return {
            "blended_balance": blended,
            "entries_count": entries_count,
            "rails": {
                "eip155:8453:USDC": {
                    "atomic": int(round(blended * 1_000_000)),
                    "decimal": f"{blended:.6f}",
                    "decimals": 6,
                },
            },
        }

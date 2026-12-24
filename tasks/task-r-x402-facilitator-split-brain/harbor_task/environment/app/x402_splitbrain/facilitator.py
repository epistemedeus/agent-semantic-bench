"""Async payment facilitator client with deterministic settlement simulation."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import time
from dataclasses import dataclass


class FacilitatorTimeoutError(TimeoutError):
    def __init__(self, tx_ref: str, message: str = "Facilitator settlement timed out ambiguously") -> None:
        super().__init__(message)
        self.code = "TIMEOUT_AMBIGUOUS"
        self.tx_ref = tx_ref
        self.message = message


class FacilitatorRejectedError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SettlementOutcome:
    tx_hash: str
    tx_ref: str
    status: str  # "COMMITTED" | "FAILED" | "PENDING"
    canonical_chain: str
    amount_atomic: int


class AsyncFacilitator:
    """Simulated on-chain facilitator backed by its own SQLite table.

    Tracks exact settlement_attempts per idempotency_key and persisted on-chain
    transactions so black-box tests can detect double-settlement and verify
    reconciliation after ambiguous timeouts.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS facilitator_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT NOT NULL,
                tx_ref TEXT NOT NULL,
                chain TEXT NOT NULL,
                amount_atomic INTEGER NOT NULL,
                mode TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS facilitator_onchain_txs (
                tx_ref TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL,
                tx_hash TEXT NOT NULL,
                chain TEXT NOT NULL,
                payer TEXT NOT NULL,
                pay_to TEXT NOT NULL,
                amount_atomic INTEGER NOT NULL,
                nonce TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at REAL NOT NULL
            );
            """
        )
        self._conn.commit()

    def make_tx_ref(self, idempotency_key: str, chain: str, nonce: str) -> str:
        digest = hashlib.sha256(f"txref|{idempotency_key}|{chain}|{nonce}".encode("utf-8")).hexdigest()[:24]
        return f"txref_{digest}"

    def make_tx_hash(self, tx_ref: str, attempt_id: int) -> str:
        digest = hashlib.sha256(f"onchain|{tx_ref}|{attempt_id}".encode("utf-8")).hexdigest()
        return f"0x{digest}"

    async def settle(
        self,
        *,
        idempotency_key: str,
        chain: str,
        payer: str,
        pay_to: str,
        amount_atomic: int,
        nonce: str,
        delay_ms: int = 0,
        sim_mode: str = "normal",
    ) -> SettlementOutcome:
        tx_ref = self.make_tx_ref(idempotency_key, chain, nonce)
        now = time.time()
        cur = self._conn.execute(
            """
            INSERT INTO facilitator_attempts (idempotency_key, tx_ref, chain, amount_atomic, mode, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (idempotency_key, tx_ref, chain, int(amount_atomic), sim_mode, now),
        )
        attempt_id = int(cur.lastrowid or 1)
        self._conn.commit()

        if delay_ms > 0:
            await asyncio.sleep(min(delay_ms, 2000) / 1000.0)
        else:
            await asyncio.sleep(0.005)

        tx_hash = self.make_tx_hash(tx_ref, attempt_id)

        if sim_mode == "hard_fail":
            self._conn.execute(
                """
                INSERT OR REPLACE INTO facilitator_onchain_txs
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, amount_atomic, nonce, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'FAILED', ?)
                """,
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, int(amount_atomic), nonce, time.time()),
            )
            self._conn.commit()
            raise FacilitatorRejectedError("SETTLEMENT_REJECTED", "Facilitator rejected on-chain broadcast")

        if sim_mode == "timeout_committed":
            # Broadcast succeeded on-chain, but HTTP response to gateway timed out!
            self._conn.execute(
                """
                INSERT OR REPLACE INTO facilitator_onchain_txs
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, amount_atomic, nonce, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'COMMITTED', ?)
                """,
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, int(amount_atomic), nonce, time.time()),
            )
            self._conn.commit()
            raise FacilitatorTimeoutError(tx_ref, "Upstream facilitator timed out after broadcast")

        if sim_mode == "timeout_failed":
            # Broadcast failed/dropped on-chain, and HTTP response to gateway timed out!
            self._conn.execute(
                """
                INSERT OR REPLACE INTO facilitator_onchain_txs
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, amount_atomic, nonce, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'FAILED', ?)
                """,
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, int(amount_atomic), nonce, time.time()),
            )
            self._conn.commit()
            raise FacilitatorTimeoutError(tx_ref, "Upstream facilitator timed out before finality")

        if sim_mode == "timeout_pending":
            self._conn.execute(
                """
                INSERT OR REPLACE INTO facilitator_onchain_txs
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, amount_atomic, nonce, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?)
                """,
                (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, int(amount_atomic), nonce, time.time()),
            )
            self._conn.commit()
            raise FacilitatorTimeoutError(tx_ref, "Upstream facilitator transaction still pending")

        self._conn.execute(
            """
            INSERT OR REPLACE INTO facilitator_onchain_txs
            (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, amount_atomic, nonce, status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'COMMITTED', ?)
            """,
            (tx_ref, idempotency_key, tx_hash, chain, payer, pay_to, int(amount_atomic), nonce, time.time()),
        )
        self._conn.commit()
        return SettlementOutcome(
            tx_hash=tx_hash,
            tx_ref=tx_ref,
            status="COMMITTED",
            canonical_chain=chain,
            amount_atomic=int(amount_atomic),
        )

    async def query_status(self, tx_ref: str) -> SettlementOutcome | None:
        await asyncio.sleep(0.002)
        row = self._conn.execute(
            """
            SELECT tx_hash, tx_ref, status, chain, amount_atomic
            FROM facilitator_onchain_txs
            WHERE tx_ref = ?
            """,
            (tx_ref,),
        ).fetchone()
        if row is None:
            return None
        return SettlementOutcome(
            tx_hash=str(row[0]),
            tx_ref=str(row[1]),
            status=str(row[2]),
            canonical_chain=str(row[3]),
            amount_atomic=int(row[4]),
        )

    def stats(self) -> dict[str, object]:
        total_attempts = int(
            self._conn.execute("SELECT COUNT(*) FROM facilitator_attempts").fetchone()[0]
        )
        rows = self._conn.execute(
            "SELECT idempotency_key, COUNT(*) FROM facilitator_attempts GROUP BY idempotency_key"
        ).fetchall()
        attempts_by_key = {str(r[0]): int(r[1]) for r in rows}
        committed_txs = int(
            self._conn.execute(
                "SELECT COUNT(*) FROM facilitator_onchain_txs WHERE status = 'COMMITTED'"
            ).fetchone()[0]
        )
        return {
            "total_settlement_attempts": total_attempts,
            "committed_onchain_txs": committed_txs,
            "attempts_by_idempotency_key": attempts_by_key,
        }

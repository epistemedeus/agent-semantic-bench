"""Nonce replay protection store."""

from __future__ import annotations

import sqlite3


class NonceReplayError(ValueError):
    def __init__(self, message: str = "Payment nonce has already been used") -> None:
        super().__init__(message)
        self.code = "NONCE_REPLAYED"
        self.message = message


class NonceStore:
    """Starter defect: in-memory set keyed only by (raw_chain, nonce)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._seen: set[tuple[str, str]] = set()

    def reserve_nonce(self, chain: str, payer: str, nonce: str, idempotency_key: str) -> None:
        key = (chain, nonce)
        if key in self._seen:
            raise NonceReplayError(f"Nonce already seen for {chain}: {nonce}")
        self._seen.add(key)

    def mark_settled(self, chain: str, payer: str, nonce: str) -> None:
        self._seen.add((chain, nonce))

    def release_nonce(self, chain: str, payer: str, nonce: str) -> None:
        self._seen.discard((chain, nonce))

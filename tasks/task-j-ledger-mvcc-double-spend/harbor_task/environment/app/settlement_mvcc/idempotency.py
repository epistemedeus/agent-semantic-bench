"""Idempotency key storage and lookup."""

from __future__ import annotations

import json
import sqlite3
from typing import Any


def lookup_idempotency(
    conn: sqlite3.Connection,
    idempotency_key: str | None,
) -> tuple[int, dict[str, Any]] | None:
    """Return cached (status_code, response_body) if key exists.

    Starter defect: does not compare payload hashes and is called outside
    an atomic serialized transaction.
    """
    if not idempotency_key:
        return None
    row = conn.execute(
        "SELECT status_code, response_json FROM idempotency_records WHERE idempotency_key = ?",
        (idempotency_key,),
    ).fetchone()
    if row is None:
        return None
    body = json.loads(row["response_json"])
    body["replayed"] = True
    return int(row["status_code"]), body


def save_idempotency(
    conn: sqlite3.Connection,
    idempotency_key: str | None,
    status_code: int,
    body: dict[str, Any],
) -> None:
    if not idempotency_key:
        return
    conn.execute(
        "INSERT OR REPLACE INTO idempotency_records (idempotency_key, status_code, response_json) VALUES (?, ?, ?)",
        (idempotency_key, status_code, json.dumps(body, sort_keys=True)),
    )

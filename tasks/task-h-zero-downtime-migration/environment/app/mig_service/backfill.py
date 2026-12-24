"""Batched backfill from accounts_v1 to accounts_v2."""

from __future__ import annotations

import time

from .db import get_connection, normalize_email, table_exists, utc_now_iso
from .dual_write import ServiceError


def run_backfill(
    db_path: str,
    batch_size: int = 20,
    batch_delay_ms: int = 0,
) -> dict:
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size <= 0:
        raise ServiceError(400, "batch_size must be a positive integer")
    if isinstance(batch_delay_ms, bool) or not isinstance(batch_delay_ms, int) or batch_delay_ms < 0:
        raise ServiceError(400, "batch_delay_ms must be a non-negative integer")

    conn = get_connection(db_path)
    try:
        if not table_exists(conn, "accounts_v2"):
            raise ServiceError(409, "cannot backfill before expand")
        conn.execute(
            "UPDATE migration_state SET phase = 'backfill', updated_at = ? WHERE id = 1",
            (utc_now_iso(),),
        )
        conn.commit()
        rows = conn.execute(
            "SELECT id, email, balance_cents, status, updated_at, version FROM accounts_v1 ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()

    processed = 0
    for idx in range(0, len(rows), batch_size):
        batch = rows[idx : idx + batch_size]
        if batch_delay_ms > 0:
            time.sleep(batch_delay_ms / 1000.0)
        # BUG (Defect a): INSERT OR REPLACE unconditionally clobbers newer dual-written
        # rows in accounts_v2 and resurrects rows deleted while backfill is in flight.
        wconn = get_connection(db_path)
        try:
            for r in batch:
                wconn.execute(
                    """
                    INSERT OR REPLACE INTO accounts_v2
                    (id, email_normalized, balance_minor, currency, status, updated_at, version)
                    VALUES (?, ?, ?, 'USD', ?, ?, ?)
                    """,
                    (
                        r["id"],
                        normalize_email(r["email"]),
                        int(r["balance_cents"]),
                        r["status"],
                        r["updated_at"],
                        int(r["version"]),
                    ),
                )
                processed += 1
            wconn.commit()
        finally:
            wconn.close()

    return {"phase": "backfill", "processed": processed}

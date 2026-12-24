"""Cutover to v2 and rollback to v1."""

from __future__ import annotations

from .db import get_connection, table_exists, utc_now_iso
from .dual_write import ServiceError


def cutover_to_v2(db_path: str) -> dict:
    conn = get_connection(db_path)
    try:
        if not table_exists(conn, "accounts_v2"):
            raise ServiceError(409, "cannot cutover before expand and backfill")
        conn.execute(
            "UPDATE migration_state SET phase = 'cutover', updated_at = ? WHERE id = 1",
            (utc_now_iso(),),
        )
        conn.commit()
        return {"phase": "cutover"}
    finally:
        conn.close()


def rollback_to_v1(db_path: str) -> dict:
    # BUG (Defect c): flips phase back to v1 without reverse-syncing inserts, updates,
    # transfers, or deletes that occurred in accounts_v2 during cutover!
    conn = get_connection(db_path)
    try:
        conn.execute(
            "UPDATE migration_state SET phase = 'v1', updated_at = ? WHERE id = 1",
            (utc_now_iso(),),
        )
        conn.commit()
        return {"phase": "v1", "synced_rows": 0, "deleted_rows": 0}
    finally:
        conn.close()

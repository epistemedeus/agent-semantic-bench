"""SQLite connection and base schema helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import sqlite3

VALID_STATUSES = ("active", "frozen", "closed")
VALID_PHASES = ("v1", "expand", "backfill", "cutover")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_connection(db_path: str) -> sqlite3.Connection:
    # BUG (Defect e): short timeout, no WAL mode, no busy_timeout, default deferred transactions.
    conn = sqlite3.connect(db_path, timeout=0.05)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts_v1 (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                balance_cents INTEGER NOT NULL CHECK(balance_cents >= 0),
                status TEXT NOT NULL CHECK(status IN ('active', 'frozen', 'closed')),
                updated_at TEXT NOT NULL,
                version INTEGER NOT NULL CHECK(version >= 1)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS migration_state (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                phase TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO migration_state (id, phase, updated_at) VALUES (1, 'v1', ?)",
                (utc_now_iso(),),
            )
        conn.commit()
    finally:
        conn.close()


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None

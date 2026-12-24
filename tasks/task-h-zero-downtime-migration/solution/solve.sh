#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/mig_service"

cat <<'PY' > "${PKG}/db.py"
"""SQLite connection, WAL configuration, and atomic transaction helpers."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3
import time
from typing import Callable, Iterator, TypeVar

VALID_STATUSES = ("active", "frozen", "closed")
VALID_PHASES = ("v1", "expand", "backfill", "cutover")

T = TypeVar("T")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=15.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def immediate_tx(db_path: str) -> Iterator[sqlite3.Connection]:
    """Open a WAL connection and execute inside an atomic BEGIN IMMEDIATE transaction."""
    conn = get_connection(db_path)
    try:
        for attempt in range(40):
            try:
                conn.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                    if attempt == 39:
                        raise
                    time.sleep(0.01 * (attempt % 5 + 1))
                else:
                    raise
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def init_db(db_path: str) -> None:
    with immediate_tx(db_path) as conn:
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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts_tombstones (
                id TEXT PRIMARY KEY,
                deleted_version INTEGER NOT NULL,
                deleted_at TEXT NOT NULL
            )
            """
        )
        row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO migration_state (id, phase, updated_at) VALUES (1, 'v1', ?)",
                (utc_now_iso(),),
            )


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None
PY

cat <<'PY' > "${PKG}/migrations.py"
"""Idempotent schema expansion and migration phase state management."""

from __future__ import annotations

from .db import get_connection, immediate_tx, normalize_email, table_exists, utc_now_iso


def get_phase(db_path: str) -> str:
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        return str(row["phase"]) if row else "v1"
    finally:
        conn.close()


def set_phase(db_path: str, phase: str) -> None:
    with immediate_tx(db_path) as conn:
        conn.execute(
            "UPDATE migration_state SET phase = ?, updated_at = ? WHERE id = 1",
            (phase, utc_now_iso()),
        )


def expand_schema(db_path: str) -> dict:
    """Idempotently create accounts_v2 with full constraint parity and advance v1 -> expand."""
    with immediate_tx(db_path) as conn:
        already_existed = table_exists(conn, "accounts_v2")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts_v2 (
                id TEXT PRIMARY KEY,
                email_normalized TEXT NOT NULL UNIQUE,
                balance_minor INTEGER NOT NULL CHECK(balance_minor >= 0),
                currency TEXT NOT NULL DEFAULT 'USD',
                status TEXT NOT NULL CHECK(status IN ('active', 'frozen', 'closed')),
                updated_at TEXT NOT NULL,
                version INTEGER NOT NULL CHECK(version >= 1)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts_tombstones (
                id TEXT PRIMARY KEY,
                deleted_version INTEGER NOT NULL,
                deleted_at TEXT NOT NULL
            )
            """
        )
        row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        current_phase = str(row["phase"]) if row else "v1"
        if current_phase == "v1":
            conn.execute(
                "UPDATE migration_state SET phase = 'expand', updated_at = ? WHERE id = 1",
                (utc_now_iso(),),
            )
            new_phase = "expand"
        else:
            new_phase = current_phase
        return {
            "phase": new_phase,
            "v2_created": not already_existed,
            "already_expanded": already_existed,
        }


def get_migration_status(db_path: str) -> dict:
    conn = get_connection(db_path)
    try:
        phase_row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        phase = str(phase_row["phase"]) if phase_row else "v1"
        v1_count = int(conn.execute("SELECT COUNT(*) FROM accounts_v1").fetchone()[0])
        v2_exists = table_exists(conn, "accounts_v2")
        v2_count = (
            int(conn.execute("SELECT COUNT(*) FROM accounts_v2").fetchone()[0])
            if v2_exists
            else 0
        )
        return {
            "phase": phase,
            "v1_count": v1_count,
            "v2_exists": v2_exists,
            "v2_count": v2_count,
        }
    finally:
        conn.close()


def verify_consistency(db_path: str) -> dict:
    with immediate_tx(db_path) as conn:
        phase_row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        phase = str(phase_row["phase"]) if phase_row else "v1"
        v2_exists = table_exists(conn, "accounts_v2")
        v1_rows = {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, email, balance_cents, status, updated_at, version FROM accounts_v1"
            ).fetchall()
        }
        if not v2_exists:
            return {
                "consistent": phase == "v1",
                "phase": phase,
                "v1_count": len(v1_rows),
                "v2_count": 0,
                "mismatches": [] if phase == "v1" else ["accounts_v2 does not exist"],
            }
        v2_rows = {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, email_normalized, balance_minor, currency, status, updated_at, version FROM accounts_v2"
            ).fetchall()
        }
        mismatches: list[str] = []
        all_ids = sorted(set(v1_rows.keys()) | set(v2_rows.keys()))
        for acc_id in all_ids:
            r1 = v1_rows.get(acc_id)
            r2 = v2_rows.get(acc_id)
            if r1 is None:
                mismatches.append(f"{acc_id}: missing in accounts_v1")
                continue
            if r2 is None:
                mismatches.append(f"{acc_id}: missing in accounts_v2")
                continue
            if (normalize_email(r1["email"]) != r2["email_normalized"]
                    or int(r1["balance_cents"]) != int(r2["balance_minor"])
                    or r1["status"] != r2["status"]
                    or int(r1["version"]) != int(r2["version"])):
                mismatches.append(
                    f"{acc_id}: v1=({normalize_email(r1['email'])},{r1['balance_cents']},{r1['status']},v{r1['version']}) "
                    f"!= v2=({r2['email_normalized']},{r2['balance_minor']},{r2['status']},v{r2['version']})"
                )
        return {
            "consistent": len(mismatches) == 0,
            "phase": phase,
            "v1_count": len(v1_rows),
            "v2_count": len(v2_rows),
            "mismatches": mismatches,
        }
PY

cat <<'PY' > "${PKG}/dual_write.py"
"""Atomic account CRUD and transfer operations with phased dual-write and reverse dual-write."""

from __future__ import annotations

import sqlite3
import uuid

from .db import (
    VALID_STATUSES,
    get_connection,
    immediate_tx,
    normalize_email,
    table_exists,
    utc_now_iso,
)


class ServiceError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _row_to_account_v1(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "balance_cents": int(row["balance_cents"]),
        "status": row["status"],
        "updated_at": row["updated_at"],
        "version": int(row["version"]),
    }


def _row_to_account_v2(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "email": row["email_normalized"],
        "balance_cents": int(row["balance_minor"]),
        "currency": row["currency"],
        "status": row["status"],
        "updated_at": row["updated_at"],
        "version": int(row["version"]),
    }


def _tx_phase(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
    return str(row["phase"]) if row else "v1"


def _check_email_available(conn: sqlite3.Connection, email_norm: str, exclude_id: str | None = None) -> None:
    if exclude_id is None:
        hit_v1 = conn.execute(
            "SELECT 1 FROM accounts_v1 WHERE lower(trim(email)) = ?",
            (email_norm,),
        ).fetchone()
    else:
        hit_v1 = conn.execute(
            "SELECT 1 FROM accounts_v1 WHERE lower(trim(email)) = ? AND id != ?",
            (email_norm, exclude_id),
        ).fetchone()
    if hit_v1 is not None:
        raise ServiceError(409, f"duplicate normalized email: {email_norm}")
    if table_exists(conn, "accounts_v2"):
        if exclude_id is None:
            hit_v2 = conn.execute(
                "SELECT 1 FROM accounts_v2 WHERE email_normalized = ?",
                (email_norm,),
            ).fetchone()
        else:
            hit_v2 = conn.execute(
                "SELECT 1 FROM accounts_v2 WHERE email_normalized = ? AND id != ?",
                (email_norm, exclude_id),
            ).fetchone()
        if hit_v2 is not None:
            raise ServiceError(409, f"duplicate normalized email: {email_norm}")


def _upsert_v2(
    conn: sqlite3.Connection,
    acc_id: str,
    email_norm: str,
    balance_minor: int,
    status: str,
    updated_at: str,
    version: int,
) -> None:
    conn.execute(
        """
        INSERT INTO accounts_v2
            (id, email_normalized, balance_minor, currency, status, updated_at, version)
        VALUES (?, ?, ?, 'USD', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            email_normalized = excluded.email_normalized,
            balance_minor = excluded.balance_minor,
            currency = excluded.currency,
            status = excluded.status,
            updated_at = excluded.updated_at,
            version = excluded.version
        WHERE excluded.version >= accounts_v2.version
        """,
        (acc_id, email_norm, balance_minor, status, updated_at, version),
    )


def _upsert_v1(
    conn: sqlite3.Connection,
    acc_id: str,
    email: str,
    balance_cents: int,
    status: str,
    updated_at: str,
    version: int,
) -> None:
    conn.execute(
        """
        INSERT INTO accounts_v1
            (id, email, balance_cents, status, updated_at, version)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            email = excluded.email,
            balance_cents = excluded.balance_cents,
            status = excluded.status,
            updated_at = excluded.updated_at,
            version = excluded.version
        WHERE excluded.version >= accounts_v1.version
        """,
        (acc_id, email, balance_cents, status, updated_at, version),
    )


def create_account(
    db_path: str,
    email: str,
    balance_cents: int,
    status: str = "active",
    account_id: str | None = None,
) -> dict:
    if not isinstance(email, str) or not email.strip():
        raise ServiceError(400, "email is required")
    if isinstance(balance_cents, bool) or not isinstance(balance_cents, int) or balance_cents < 0:
        raise ServiceError(400, "balance_cents must be a non-negative integer")
    if status not in VALID_STATUSES:
        raise ServiceError(400, f"invalid status: {status}")

    acc_id = account_id or f"acc_{uuid.uuid4().hex[:12]}"
    email_trimmed = email.strip()
    email_norm = normalize_email(email)
    now = utc_now_iso()

    with immediate_tx(db_path) as conn:
        phase = _tx_phase(conn)
        _check_email_available(conn, email_norm)
        try:
            conn.execute("DELETE FROM accounts_tombstones WHERE id = ?", (acc_id,))
            if phase == "cutover":
                conn.execute(
                    """
                    INSERT INTO accounts_v2
                        (id, email_normalized, balance_minor, currency, status, updated_at, version)
                    VALUES (?, ?, ?, 'USD', ?, ?, 1)
                    """,
                    (acc_id, email_norm, balance_cents, status, now),
                )
                _upsert_v1(conn, acc_id, email_norm, balance_cents, status, now, 1)
                row = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (acc_id,)).fetchone()
                return _row_to_account_v2(row)

            conn.execute(
                """
                INSERT INTO accounts_v1 (id, email, balance_cents, status, updated_at, version)
                VALUES (?, ?, ?, ?, ?, 1)
                """,
                (acc_id, email_trimmed, balance_cents, status, now),
            )
            if phase in ("expand", "backfill") and table_exists(conn, "accounts_v2"):
                _upsert_v2(conn, acc_id, email_norm, balance_cents, status, now, 1)
            row = conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (acc_id,)).fetchone()
            return _row_to_account_v1(row)
        except sqlite3.IntegrityError as exc:
            raise ServiceError(409, f"account conflict: {exc}") from exc


def get_account(db_path: str, account_id: str) -> dict:
    conn = get_connection(db_path)
    try:
        phase = _tx_phase(conn)
        if phase == "cutover":
            row = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                raise ServiceError(404, f"account not found: {account_id}")
            return _row_to_account_v2(row)
        row = conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise ServiceError(404, f"account not found: {account_id}")
        return _row_to_account_v1(row)
    finally:
        conn.close()


def list_accounts(db_path: str) -> list[dict]:
    conn = get_connection(db_path)
    try:
        phase = _tx_phase(conn)
        if phase == "cutover":
            rows = conn.execute("SELECT * FROM accounts_v2 ORDER BY id ASC").fetchall()
            return [_row_to_account_v2(r) for r in rows]
        rows = conn.execute("SELECT * FROM accounts_v1 ORDER BY id ASC").fetchall()
        return [_row_to_account_v1(r) for r in rows]
    finally:
        conn.close()


def update_account(
    db_path: str,
    account_id: str,
    email: str | None = None,
    balance_cents: int | None = None,
    status: str | None = None,
) -> dict:
    if email is not None and (not isinstance(email, str) or not email.strip()):
        raise ServiceError(400, "email must be a non-empty string")
    if balance_cents is not None and (
        isinstance(balance_cents, bool) or not isinstance(balance_cents, int) or balance_cents < 0
    ):
        raise ServiceError(400, "balance_cents must be a non-negative integer")
    if status is not None and status not in VALID_STATUSES:
        raise ServiceError(400, f"invalid status: {status}")

    now = utc_now_iso()
    with immediate_tx(db_path) as conn:
        phase = _tx_phase(conn)
        try:
            if phase == "cutover":
                row = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (account_id,)).fetchone()
                if row is None:
                    raise ServiceError(404, f"account not found: {account_id}")
                new_email_norm = normalize_email(email) if email is not None else str(row["email_normalized"])
                if email is not None:
                    _check_email_available(conn, new_email_norm, exclude_id=account_id)
                new_bal = balance_cents if balance_cents is not None else int(row["balance_minor"])
                new_status = status if status is not None else str(row["status"])
                new_ver = int(row["version"]) + 1
                conn.execute(
                    """
                    UPDATE accounts_v2
                    SET email_normalized = ?, balance_minor = ?, status = ?, updated_at = ?, version = ?
                    WHERE id = ?
                    """,
                    (new_email_norm, new_bal, new_status, now, new_ver, account_id),
                )
                _upsert_v1(conn, account_id, new_email_norm, new_bal, new_status, now, new_ver)
                updated = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (account_id,)).fetchone()
                return _row_to_account_v2(updated)

            row = conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                raise ServiceError(404, f"account not found: {account_id}")
            new_email_raw = email.strip() if email is not None else str(row["email"])
            new_email_norm = normalize_email(new_email_raw)
            if email is not None:
                _check_email_available(conn, new_email_norm, exclude_id=account_id)
            new_bal = balance_cents if balance_cents is not None else int(row["balance_cents"])
            new_status = status if status is not None else str(row["status"])
            new_ver = int(row["version"]) + 1
            conn.execute(
                """
                UPDATE accounts_v1
                SET email = ?, balance_cents = ?, status = ?, updated_at = ?, version = ?
                WHERE id = ?
                """,
                (new_email_raw, new_bal, new_status, now, new_ver, account_id),
            )
            if phase in ("expand", "backfill") and table_exists(conn, "accounts_v2"):
                _upsert_v2(conn, account_id, new_email_norm, new_bal, new_status, now, new_ver)
            updated = conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (account_id,)).fetchone()
            return _row_to_account_v1(updated)
        except sqlite3.IntegrityError as exc:
            raise ServiceError(409, f"account conflict: {exc}") from exc


def delete_account(db_path: str, account_id: str) -> dict:
    now = utc_now_iso()
    with immediate_tx(db_path) as conn:
        phase = _tx_phase(conn)
        if phase == "cutover":
            row = conn.execute("SELECT version FROM accounts_v2 WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                raise ServiceError(404, f"account not found: {account_id}")
            del_ver = int(row["version"])
            conn.execute("DELETE FROM accounts_v2 WHERE id = ?", (account_id,))
            conn.execute("DELETE FROM accounts_v1 WHERE id = ?", (account_id,))
        else:
            row = conn.execute("SELECT version FROM accounts_v1 WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                raise ServiceError(404, f"account not found: {account_id}")
            del_ver = int(row["version"])
            conn.execute("DELETE FROM accounts_v1 WHERE id = ?", (account_id,))
            if phase in ("expand", "backfill") and table_exists(conn, "accounts_v2"):
                conn.execute("DELETE FROM accounts_v2 WHERE id = ?", (account_id,))

        conn.execute(
            """
            INSERT INTO accounts_tombstones (id, deleted_version, deleted_at)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                deleted_version = MAX(accounts_tombstones.deleted_version, excluded.deleted_version),
                deleted_at = excluded.deleted_at
            """,
            (account_id, del_ver, now),
        )
        return {"deleted": True, "id": account_id}


def transfer_funds(
    db_path: str,
    from_id: str,
    to_id: str,
    amount_cents: int,
) -> dict:
    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int) or amount_cents <= 0:
        raise ServiceError(400, "amount_cents must be a positive integer")
    if from_id == to_id:
        raise ServiceError(400, "cannot transfer to the same account")

    now = utc_now_iso()
    with immediate_tx(db_path) as conn:
        phase = _tx_phase(conn)
        if phase == "cutover":
            src = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (from_id,)).fetchone()
            dst = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (to_id,)).fetchone()
            if src is None:
                raise ServiceError(404, f"account not found: {from_id}")
            if dst is None:
                raise ServiceError(404, f"account not found: {to_id}")
            if src["status"] != "active" or dst["status"] != "active":
                raise ServiceError(409, "both accounts must be active")
            src_bal = int(src["balance_minor"])
            dst_bal = int(dst["balance_minor"])
            if src_bal < amount_cents:
                raise ServiceError(409, "insufficient funds")
            new_src_bal = src_bal - amount_cents
            new_dst_bal = dst_bal + amount_cents
            new_src_ver = int(src["version"]) + 1
            new_dst_ver = int(dst["version"]) + 1
            conn.execute(
                "UPDATE accounts_v2 SET balance_minor = ?, updated_at = ?, version = ? WHERE id = ?",
                (new_src_bal, now, new_src_ver, from_id),
            )
            conn.execute(
                "UPDATE accounts_v2 SET balance_minor = ?, updated_at = ?, version = ? WHERE id = ?",
                (new_dst_bal, now, new_dst_ver, to_id),
            )
            _upsert_v1(conn, from_id, str(src["email_normalized"]), new_src_bal, str(src["status"]), now, new_src_ver)
            _upsert_v1(conn, to_id, str(dst["email_normalized"]), new_dst_bal, str(dst["status"]), now, new_dst_ver)
            u_src = _row_to_account_v2(conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (from_id,)).fetchone())
            u_dst = _row_to_account_v2(conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (to_id,)).fetchone())
            return {"from_account": u_src, "to_account": u_dst, "amount_cents": amount_cents}

        src = conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (from_id,)).fetchone()
        dst = conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (to_id,)).fetchone()
        if src is None:
            raise ServiceError(404, f"account not found: {from_id}")
        if dst is None:
            raise ServiceError(404, f"account not found: {to_id}")
        if src["status"] != "active" or dst["status"] != "active":
            raise ServiceError(409, "both accounts must be active")
        src_bal = int(src["balance_cents"])
        dst_bal = int(dst["balance_cents"])
        if src_bal < amount_cents:
            raise ServiceError(409, "insufficient funds")
        new_src_bal = src_bal - amount_cents
        new_dst_bal = dst_bal + amount_cents
        new_src_ver = int(src["version"]) + 1
        new_dst_ver = int(dst["version"]) + 1
        conn.execute(
            "UPDATE accounts_v1 SET balance_cents = ?, updated_at = ?, version = ? WHERE id = ?",
            (new_src_bal, now, new_src_ver, from_id),
        )
        conn.execute(
            "UPDATE accounts_v1 SET balance_cents = ?, updated_at = ?, version = ? WHERE id = ?",
            (new_dst_bal, now, new_dst_ver, to_id),
        )
        if phase in ("expand", "backfill") and table_exists(conn, "accounts_v2"):
            _upsert_v2(conn, from_id, normalize_email(str(src["email"])), new_src_bal, str(src["status"]), now, new_src_ver)
            _upsert_v2(conn, to_id, normalize_email(str(dst["email"])), new_dst_bal, str(dst["status"]), now, new_dst_ver)
        u_src = _row_to_account_v1(conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (from_id,)).fetchone())
        u_dst = _row_to_account_v1(conn.execute("SELECT * FROM accounts_v1 WHERE id = ?", (to_id,)).fetchone())
        return {"from_account": u_src, "to_account": u_dst, "amount_cents": amount_cents}
PY

cat <<'PY' > "${PKG}/backfill.py"
"""Safe batched backfill from accounts_v1 to accounts_v2 with version & tombstone guards."""

from __future__ import annotations

import time

from .db import get_connection, immediate_tx, normalize_email, table_exists, utc_now_iso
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

    with immediate_tx(db_path) as conn:
        phase_row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        phase = str(phase_row["phase"]) if phase_row else "v1"
        if phase == "v1" or not table_exists(conn, "accounts_v2"):
            raise ServiceError(409, "cannot backfill before expand")
        if phase == "expand":
            conn.execute(
                "UPDATE migration_state SET phase = 'backfill', updated_at = ? WHERE id = 1",
                (utc_now_iso(),),
            )
            phase = "backfill"

    # Snapshot rows in cursor order, then apply conditional versioned upserts in small
    # BEGIN IMMEDIATE batches while skipping any row tombstoned/deleted since snapshot.
    rconn = get_connection(db_path)
    try:
        snapshot = [
            dict(r)
            for r in rconn.execute(
                "SELECT id, email, balance_cents, status, updated_at, version FROM accounts_v1 ORDER BY id ASC"
            ).fetchall()
        ]
    finally:
        rconn.close()

    processed = 0
    for idx in range(0, len(snapshot), batch_size):
        batch = snapshot[idx : idx + batch_size]
        if batch_delay_ms > 0:
            time.sleep(batch_delay_ms / 1000.0)
        with immediate_tx(db_path) as wconn:
            for r in batch:
                acc_id = str(r["id"])
                snap_ver = int(r["version"])
                tomb = wconn.execute(
                    "SELECT deleted_version FROM accounts_tombstones WHERE id = ?",
                    (acc_id,),
                ).fetchone()
                if tomb is not None and int(tomb["deleted_version"]) >= snap_ver:
                    continue
                still_in_v1 = wconn.execute(
                    "SELECT 1 FROM accounts_v1 WHERE id = ?",
                    (acc_id,),
                ).fetchone()
                if still_in_v1 is None:
                    continue
                wconn.execute(
                    """
                    INSERT INTO accounts_v2
                        (id, email_normalized, balance_minor, currency, status, updated_at, version)
                    VALUES (?, ?, ?, 'USD', ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        email_normalized = excluded.email_normalized,
                        balance_minor = excluded.balance_minor,
                        currency = excluded.currency,
                        status = excluded.status,
                        updated_at = excluded.updated_at,
                        version = excluded.version
                    WHERE excluded.version > accounts_v2.version
                    """,
                    (
                        acc_id,
                        normalize_email(str(r["email"])),
                        int(r["balance_cents"]),
                        str(r["status"]),
                        str(r["updated_at"]),
                        snap_ver,
                    ),
                )
                processed += 1

    return {"phase": phase, "processed": processed}
PY

cat <<'PY' > "${PKG}/rollback.py"
"""Atomic cutover to v2 and zero-data-loss rollback to v1."""

from __future__ import annotations

from .db import immediate_tx, normalize_email, table_exists, utc_now_iso
from .dual_write import ServiceError


def cutover_to_v2(db_path: str) -> dict:
    with immediate_tx(db_path) as conn:
        phase_row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        phase = str(phase_row["phase"]) if phase_row else "v1"
        if phase == "v1" or not table_exists(conn, "accounts_v2"):
            raise ServiceError(409, "cannot cutover before expand and backfill")
        if phase == "cutover":
            return {"phase": "cutover", "already_cutover": True}

        # Reconcile any unbackfilled v1 rows safely before flipping primary to v2.
        v1_rows = conn.execute(
            "SELECT id, email, balance_cents, status, updated_at, version FROM accounts_v1"
        ).fetchall()
        v1_ids = set()
        for r in v1_rows:
            v1_ids.add(str(r["id"]))
            conn.execute(
                """
                INSERT INTO accounts_v2
                    (id, email_normalized, balance_minor, currency, status, updated_at, version)
                VALUES (?, ?, ?, 'USD', ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    email_normalized = excluded.email_normalized,
                    balance_minor = excluded.balance_minor,
                    currency = excluded.currency,
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    version = excluded.version
                WHERE excluded.version > accounts_v2.version
                """,
                (
                    str(r["id"]),
                    normalize_email(str(r["email"])),
                    int(r["balance_cents"]),
                    str(r["status"]),
                    str(r["updated_at"]),
                    int(r["version"]),
                ),
            )
        # Remove any stale rows in v2 that were deleted from v1 before cutover.
        v2_ids = {
            str(r["id"]) for r in conn.execute("SELECT id FROM accounts_v2").fetchall()
        }
        for stale_id in v2_ids - v1_ids:
            conn.execute("DELETE FROM accounts_v2 WHERE id = ?", (stale_id,))

        conn.execute(
            "UPDATE migration_state SET phase = 'cutover', updated_at = ? WHERE id = 1",
            (utc_now_iso(),),
        )
        return {"phase": "cutover", "already_cutover": False}


def rollback_to_v1(db_path: str) -> dict:
    """Atomically reverse-sync all v2 inserts, updates, transfers, and deletes into v1."""
    with immediate_tx(db_path) as conn:
        phase_row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        phase = str(phase_row["phase"]) if phase_row else "v1"
        synced_rows = 0
        deleted_rows = 0

        if table_exists(conn, "accounts_v2"):
            v2_rows = conn.execute(
                "SELECT id, email_normalized, balance_minor, status, updated_at, version FROM accounts_v2"
            ).fetchall()
            v2_ids = set()
            for r in v2_rows:
                acc_id = str(r["id"])
                v2_ids.add(acc_id)
                cur = conn.execute(
                    """
                    INSERT INTO accounts_v1
                        (id, email, balance_cents, status, updated_at, version)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        email = excluded.email,
                        balance_cents = excluded.balance_cents,
                        status = excluded.status,
                        updated_at = excluded.updated_at,
                        version = excluded.version
                    WHERE excluded.version > accounts_v1.version
                    """,
                    (
                        acc_id,
                        str(r["email_normalized"]),
                        int(r["balance_minor"]),
                        str(r["status"]),
                        str(r["updated_at"]),
                        int(r["version"]),
                    ),
                )
                if cur.rowcount > 0:
                    synced_rows += 1

            # Propagate deletes committed during cutover back into accounts_v1.
            if phase == "cutover":
                v1_ids = {
                    str(r["id"]) for r in conn.execute("SELECT id FROM accounts_v1").fetchall()
                }
                for gone_id in v1_ids - v2_ids:
                    cur = conn.execute("DELETE FROM accounts_v1 WHERE id = ?", (gone_id,))
                    deleted_rows += cur.rowcount

        conn.execute(
            "UPDATE migration_state SET phase = 'v1', updated_at = ? WHERE id = 1",
            (utc_now_iso(),),
        )
        return {
            "phase": "v1",
            "synced_rows": synced_rows,
            "deleted_rows": deleted_rows,
        }
PY

echo "Oracle solution applied to ${PKG}"

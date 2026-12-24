"""Account CRUD and transfer operations with phased dual-write."""

from __future__ import annotations

import sqlite3
import uuid

from .db import VALID_STATUSES, get_connection, table_exists, utc_now_iso
from .migrations import get_phase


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
    now = utc_now_iso()
    phase = get_phase(db_path)

    if phase == "cutover":
        # BUG (Defect c): in cutover, only writes to accounts_v2 (no reverse dual-write to v1).
        conn = get_connection(db_path)
        try:
            conn.execute(
                """
                INSERT INTO accounts_v2 (id, email_normalized, balance_minor, currency, status, updated_at, version)
                VALUES (?, ?, ?, 'USD', ?, ?, 1)
                """,
                (acc_id, email.strip(), balance_cents, status, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (acc_id,)).fetchone()
            return _row_to_account_v2(row)
        except sqlite3.IntegrityError as exc:
            raise ServiceError(409, f"account conflict: {exc}") from exc
        finally:
            conn.close()

    # BUG (Defect b): separate transactions for v1 and v2; secondary write swallows errors.
    conn1 = get_connection(db_path)
    try:
        conn1.execute(
            """
            INSERT INTO accounts_v1 (id, email, balance_cents, status, updated_at, version)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (acc_id, email.strip(), balance_cents, status, now),
        )
        conn1.commit()
        row = conn1.execute("SELECT * FROM accounts_v1 WHERE id = ?", (acc_id,)).fetchone()
        result = _row_to_account_v1(row)
    except sqlite3.IntegrityError as exc:
        raise ServiceError(409, f"account conflict: {exc}") from exc
    finally:
        conn1.close()

    if phase in ("expand", "backfill"):
        conn2 = get_connection(db_path)
        try:
            if table_exists(conn2, "accounts_v2"):
                # BUG (Defect d): does not lowercase email_normalized in dual-write!
                conn2.execute(
                    """
                    INSERT OR REPLACE INTO accounts_v2
                    (id, email_normalized, balance_minor, currency, status, updated_at, version)
                    VALUES (?, ?, ?, 'USD', ?, ?, 1)
                    """,
                    (acc_id, email.strip(), balance_cents, status, now),
                )
                conn2.commit()
        except Exception:
            pass
        finally:
            conn2.close()

    return result


def get_account(db_path: str, account_id: str) -> dict:
    phase = get_phase(db_path)
    conn = get_connection(db_path)
    try:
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
    phase = get_phase(db_path)
    conn = get_connection(db_path)
    try:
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

    phase = get_phase(db_path)
    now = utc_now_iso()

    if phase == "cutover":
        conn = get_connection(db_path)
        try:
            row = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                raise ServiceError(404, f"account not found: {account_id}")
            new_email = email.strip() if email is not None else row["email_normalized"]
            new_bal = balance_cents if balance_cents is not None else int(row["balance_minor"])
            new_status = status if status is not None else row["status"]
            new_ver = int(row["version"]) + 1
            conn.execute(
                """
                UPDATE accounts_v2
                SET email_normalized = ?, balance_minor = ?, status = ?, updated_at = ?, version = ?
                WHERE id = ?
                """,
                (new_email, new_bal, new_status, now, new_ver, account_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM accounts_v2 WHERE id = ?", (account_id,)).fetchone()
            return _row_to_account_v2(updated)
        except sqlite3.IntegrityError as exc:
            raise ServiceError(409, f"account conflict: {exc}") from exc
        finally:
            conn.close()

    conn1 = get_connection(db_path)
    try:
        row = conn1.execute("SELECT * FROM accounts_v1 WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise ServiceError(404, f"account not found: {account_id}")
        new_email = email.strip() if email is not None else row["email"]
        new_bal = balance_cents if balance_cents is not None else int(row["balance_cents"])
        new_status = status if status is not None else row["status"]
        new_ver = int(row["version"]) + 1
        conn1.execute(
            """
            UPDATE accounts_v1
            SET email = ?, balance_cents = ?, status = ?, updated_at = ?, version = ?
            WHERE id = ?
            """,
            (new_email, new_bal, new_status, now, new_ver, account_id),
        )
        conn1.commit()
        updated = conn1.execute("SELECT * FROM accounts_v1 WHERE id = ?", (account_id,)).fetchone()
        result = _row_to_account_v1(updated)
    except sqlite3.IntegrityError as exc:
        raise ServiceError(409, f"account conflict: {exc}") from exc
    finally:
        conn1.close()

    if phase in ("expand", "backfill"):
        conn2 = get_connection(db_path)
        try:
            if table_exists(conn2, "accounts_v2"):
                conn2.execute(
                    """
                    INSERT OR REPLACE INTO accounts_v2
                    (id, email_normalized, balance_minor, currency, status, updated_at, version)
                    VALUES (?, ?, ?, 'USD', ?, ?, ?)
                    """,
                    (account_id, new_email, new_bal, new_status, now, new_ver),
                )
                conn2.commit()
        except Exception:
            pass
        finally:
            conn2.close()

    return result


def delete_account(db_path: str, account_id: str) -> dict:
    phase = get_phase(db_path)
    conn = get_connection(db_path)
    try:
        if phase == "cutover":
            cur = conn.execute("DELETE FROM accounts_v2 WHERE id = ?", (account_id,))
            conn.commit()
            if cur.rowcount == 0:
                raise ServiceError(404, f"account not found: {account_id}")
            # BUG (Defect b & c): forgets to delete from accounts_v1!
            return {"deleted": True, "id": account_id}
        cur = conn.execute("DELETE FROM accounts_v1 WHERE id = ?", (account_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise ServiceError(404, f"account not found: {account_id}")
        # BUG (Defect b): forgets to propagate DELETE to accounts_v2 during expand/backfill!
        return {"deleted": True, "id": account_id}
    finally:
        conn.close()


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

    # BUG (Defect e): reads balances outside an atomic BEGIN IMMEDIATE transaction,
    # causing lost updates and negative balances under concurrent transfers.
    from_acc = get_account(db_path, from_id)
    to_acc = get_account(db_path, to_id)

    if from_acc["status"] != "active" or to_acc["status"] != "active":
        raise ServiceError(409, "both accounts must be active")
    if from_acc["balance_cents"] < amount_cents:
        raise ServiceError(409, "insufficient funds")

    updated_from = update_account(
        db_path,
        from_id,
        balance_cents=from_acc["balance_cents"] - amount_cents,
    )
    updated_to = update_account(
        db_path,
        to_id,
        balance_cents=to_acc["balance_cents"] + amount_cents,
    )
    return {
        "from_account": updated_from,
        "to_account": updated_to,
        "amount_cents": amount_cents,
    }

"""Schema expansion and migration phase state management."""

from __future__ import annotations

from .db import get_connection, table_exists, utc_now_iso


def get_phase(db_path: str) -> str:
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT phase FROM migration_state WHERE id = 1").fetchone()
        return str(row["phase"]) if row else "v1"
    finally:
        conn.close()


def set_phase(db_path: str, phase: str) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            "UPDATE migration_state SET phase = ?, updated_at = ? WHERE id = 1",
            (phase, utc_now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def expand_schema(db_path: str) -> dict:
    """Create accounts_v2 and move phase to 'expand'."""
    conn = get_connection(db_path)
    try:
        # BUG (Defect d): non-idempotent CREATE TABLE without IF NOT EXISTS,
        # and missing UNIQUE(email_normalized), CHECK(balance_minor >= 0), and NOT NULL constraints.
        conn.execute(
            """
            CREATE TABLE accounts_v2 (
                id TEXT PRIMARY KEY,
                email_normalized TEXT,
                balance_minor INTEGER,
                currency TEXT DEFAULT 'USD',
                status TEXT,
                updated_at TEXT,
                version INTEGER
            )
            """
        )
        conn.execute(
            "UPDATE migration_state SET phase = 'expand', updated_at = ? WHERE id = 1",
            (utc_now_iso(),),
        )
        conn.commit()
        return {"phase": "expand", "v2_created": True}
    finally:
        conn.close()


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
    conn = get_connection(db_path)
    try:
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
            if (r1["email"].strip().lower() != r2["email_normalized"]
                    or r1["balance_cents"] != r2["balance_minor"]
                    or r1["status"] != r2["status"]
                    or r1["version"] != r2["version"]):
                mismatches.append(
                    f"{acc_id}: v1=({r1['email'].strip().lower()},{r1['balance_cents']},{r1['status']},v{r1['version']}) "
                    f"!= v2=({r2['email_normalized']},{r2['balance_minor']},{r2['status']},v{r2['version']})"
                )
        return {
            "consistent": len(mismatches) == 0,
            "phase": phase,
            "v1_count": len(v1_rows),
            "v2_count": len(v2_rows),
            "mismatches": mismatches,
        }
    finally:
        conn.close()

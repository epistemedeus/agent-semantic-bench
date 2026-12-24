"""Hidden adversarial verifier for Task H (Zero-Downtime Migration).

Never imports candidate code. Launches the candidate server in an isolated
-I -S child subprocess over ephemeral 127.0.0.1 HTTP with a private temp SQLite DB.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http(
    base_url: str,
    method: str,
    path: str,
    body: dict | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(base_url + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw}
        return exc.code, payload


class IsolatedServer:
    def __init__(self, app_dir: str, db_path: str) -> None:
        self.app_dir = app_dir
        self.db_path = db_path
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen[str] | None = None

    def __enter__(self) -> "IsolatedServer":
        runner = (
            "import sys; "
            "sys.path.append(sys.argv[1]); "
            "from mig_service.server import run_server; "
            "run_server(host='127.0.0.1', port=int(sys.argv[2]), db_path=sys.argv[3])"
        )
        env = {
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "MIG_DB_PATH": self.db_path,
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", runner, self.app_dir, str(self.port), self.db_path],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate(timeout=2)
                raise RuntimeError(f"Server exited early ({self.proc.returncode}): {out} {err}")
            try:
                status, _ = _http(self.base_url, "GET", "/health", timeout=1.0)
                if status == 200:
                    return self
            except Exception:
                time.sleep(0.05)
        raise RuntimeError("Timed out waiting for isolated mig_service server")

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)


@pytest.fixture()
def server(tmp_path: Path):
    app_dir = os.environ.get("MIG_SERVICE_APP_DIR")
    assert app_dir and os.path.isdir(app_dir), "MIG_SERVICE_APP_DIR must be set"
    db_path = str(tmp_path / "mig.db")
    with IsolatedServer(app_dir, db_path) as srv:
        yield srv


def _direct_rows(db_path: str, table: str) -> dict[str, dict]:
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        return {str(r["id"]): dict(r) for r in rows}
    finally:
        conn.close()


def _assert_exact_v1_v2_parity(db_path: str) -> None:
    v1 = _direct_rows(db_path, "accounts_v1")
    v2 = _direct_rows(db_path, "accounts_v2")
    assert set(v1.keys()) == set(v2.keys()), f"Row set mismatch: v1={set(v1)} v2={set(v2)}"
    for acc_id, r1 in v1.items():
        r2 = v2[acc_id]
        assert r1["email"].strip().lower() == r2["email_normalized"], f"{acc_id}: email mismatch"
        assert int(r1["balance_cents"]) == int(r2["balance_minor"]), f"{acc_id}: balance mismatch"
        assert r1["status"] == r2["status"], f"{acc_id}: status mismatch"
        assert int(r1["version"]) == int(r2["version"]), f"{acc_id}: version mismatch"
        assert r2["currency"] == "USD"


# --- Defect D: Idempotent DDL, constraint parity, email normalization ---


def test_expand_is_idempotent_and_preserves_phase(server: IsolatedServer) -> None:
    st1, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st1 == 200
    st2, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st2 == 200

    # Advancing to backfill and calling expand again must not fail or regress phase.
    st3, _ = _http(server.base_url, "POST", "/migrate/backfill")
    assert st3 == 200
    st4, payload = _http(server.base_url, "POST", "/migrate/expand")
    assert st4 == 200
    assert payload["phase"] in ("backfill", "cutover")


def test_accounts_v2_enforces_db_level_constraints(server: IsolatedServer) -> None:
    st, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st == 200

    st, _ = _http(
        server.base_url,
        "POST",
        "/accounts",
        {"id": "c1", "email": "  Alpha@Example.COM  ", "balance_cents": 100},
    )
    assert st == 201

    conn = sqlite3.connect(server.db_path, timeout=5.0)
    try:
        # UNIQUE(email_normalized)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO accounts_v2
                (id, email_normalized, balance_minor, currency, status, updated_at, version)
                VALUES ('c_dup', 'alpha@example.com', 50, 'USD', 'active', '2026-12-24T00:00:00Z', 1)
                """
            )
            conn.commit()
        conn.rollback()

        # CHECK(balance_minor >= 0)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO accounts_v2
                (id, email_normalized, balance_minor, currency, status, updated_at, version)
                VALUES ('c_neg', 'neg@example.com', -1, 'USD', 'active', '2026-12-24T00:00:00Z', 1)
                """
            )
            conn.commit()
        conn.rollback()

        # NOT NULL on email_normalized, currency, version
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO accounts_v2
                (id, email_normalized, balance_minor, currency, status, updated_at, version)
                VALUES ('c_null1', NULL, 10, 'USD', 'active', '2026-12-24T00:00:00Z', 1)
                """
            )
            conn.commit()
        conn.rollback()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO accounts_v2
                (id, email_normalized, balance_minor, currency, status, updated_at, version)
                VALUES ('c_null2', 'null2@example.com', 10, NULL, 'active', '2026-12-24T00:00:00Z', 1)
                """
            )
            conn.commit()
        conn.rollback()

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO accounts_v2
                (id, email_normalized, balance_minor, currency, status, updated_at, version)
                VALUES ('c_null3', 'null3@example.com', 10, 'USD', 'active', '2026-12-24T00:00:00Z', NULL)
                """
            )
            conn.commit()
        conn.rollback()
    finally:
        conn.close()


def test_email_normalization_consistent_across_v1_backfill_and_dual_write(server: IsolatedServer) -> None:
    st, _ = _http(
        server.base_url,
        "POST",
        "/accounts",
        {"id": "n1", "email": "  Bob.Smith@Example.COM  ", "balance_cents": 200},
    )
    assert st == 201

    st, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st == 200

    st, _ = _http(
        server.base_url,
        "POST",
        "/accounts",
        {"id": "n2", "email": "  Carol.Jones@Example.COM ", "balance_cents": 300},
    )
    assert st == 201

    st, _ = _http(server.base_url, "POST", "/migrate/backfill", {"batch_size": 5})
    assert st == 200

    v2 = _direct_rows(server.db_path, "accounts_v2")
    assert v2["n1"]["email_normalized"] == "bob.smith@example.com"
    assert v2["n2"]["email_normalized"] == "carol.jones@example.com"

    st, ver = _http(server.base_url, "GET", "/migrate/verify")
    assert st == 200
    assert ver["consistent"] is True


def test_duplicate_normalized_email_rejected_atomically(server: IsolatedServer) -> None:
    st, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st == 200

    st, _ = _http(
        server.base_url,
        "POST",
        "/accounts",
        {"id": "d1", "email": "Alice@Example.com", "balance_cents": 100},
    )
    assert st == 201

    # Case/whitespace duplicate must fail with 409 and leave NEITHER table modified.
    st, _ = _http(
        server.base_url,
        "POST",
        "/accounts",
        {"id": "d2", "email": "  alice@EXAMPLE.com  ", "balance_cents": 999},
    )
    assert st == 409

    v1 = _direct_rows(server.db_path, "accounts_v1")
    v2 = _direct_rows(server.db_path, "accounts_v2")
    assert "d2" not in v1
    assert "d2" not in v2
    _assert_exact_v1_v2_parity(server.db_path)


# --- Defect B: Atomic dual-write & delete propagation ---


def test_dual_write_propagates_updates_and_deletes_in_expand_and_backfill(server: IsolatedServer) -> None:
    for i in range(6):
        st, _ = _http(
            server.base_url,
            "POST",
            "/accounts",
            {"id": f"dw_{i}", "email": f"dw_{i}@example.com", "balance_cents": 1000},
        )
        assert st == 201

    st, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st == 200

    # Create, update, transfer, and delete during expand.
    st, _ = _http(
        server.base_url,
        "POST",
        "/accounts",
        {"id": "dw_new", "email": "DW_NEW@Example.com", "balance_cents": 500},
    )
    assert st == 201
    st, _ = _http(server.base_url, "PATCH", "/accounts/dw_0", {"balance_cents": 1250, "status": "frozen"})
    assert st == 200
    st, _ = _http(server.base_url, "DELETE", "/accounts/dw_new")
    assert st == 200

    # Backfill, then delete another pre-existing account during backfill phase.
    st, _ = _http(server.base_url, "POST", "/migrate/backfill", {"batch_size": 2})
    assert st == 200
    st, _ = _http(server.base_url, "DELETE", "/accounts/dw_1")
    assert st == 200

    v1 = _direct_rows(server.db_path, "accounts_v1")
    v2 = _direct_rows(server.db_path, "accounts_v2")
    assert "dw_new" not in v1 and "dw_new" not in v2
    assert "dw_1" not in v1 and "dw_1" not in v2
    assert v1["dw_0"]["balance_cents"] == 1250
    assert v2["dw_0"]["balance_minor"] == 1250
    assert v2["dw_0"]["version"] == 2
    _assert_exact_v1_v2_parity(server.db_path)


# --- Defect A: Backfill stale-read version clobber & deleted-row resurrection ---


def test_backfill_does_not_clobber_newer_concurrent_updates(server: IsolatedServer) -> None:
    count = 30
    for i in range(count):
        st, _ = _http(
            server.base_url,
            "POST",
            "/accounts",
            {"id": f"bf_{i:02d}", "email": f"bf_{i:02d}@example.com", "balance_cents": 1000},
        )
        assert st == 201

    st, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st == 200

    bf_result: dict = {}

    def _run_bf() -> None:
        st_bf, body = _http(
            server.base_url,
            "POST",
            "/migrate/backfill",
            {"batch_size": 5, "batch_delay_ms": 35},
            timeout=30.0,
        )
        bf_result["status"] = st_bf
        bf_result["body"] = body

    t = threading.Thread(target=_run_bf)
    t.start()
    time.sleep(0.04)

    # While backfill is sleeping between batches, update the tail accounts multiple times.
    expected_balances: dict[str, int] = {}
    for i in range(10, count):
        acc_id = f"bf_{i:02d}"
        new_bal = 5000 + i * 10
        st_u, upd = _http(
            server.base_url,
            "PATCH",
            f"/accounts/{acc_id}",
            {"balance_cents": new_bal, "email": f"UPDATED_{i:02d}@Example.COM"},
        )
        assert st_u == 200, upd
        assert upd["version"] == 2
        expected_balances[acc_id] = new_bal

    t.join(timeout=30.0)
    assert bf_result.get("status") == 200, bf_result

    v2 = _direct_rows(server.db_path, "accounts_v2")
    for acc_id, exp_bal in expected_balances.items():
        assert v2[acc_id]["balance_minor"] == exp_bal, (
            f"Backfill clobbered newer dual-written row {acc_id}: got {v2[acc_id]}"
        )
        assert v2[acc_id]["version"] == 2, f"Backfill downgraded version on {acc_id}"
        assert v2[acc_id]["email_normalized"].startswith("updated_")

    _assert_exact_v1_v2_parity(server.db_path)


def test_backfill_does_not_resurrect_concurrently_deleted_rows(server: IsolatedServer) -> None:
    for i in range(25):
        st, _ = _http(
            server.base_url,
            "POST",
            "/accounts",
            {"id": f"del_{i:02d}", "email": f"del_{i:02d}@example.com", "balance_cents": 700},
        )
        assert st == 201

    st, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st == 200

    bf_result: dict = {}

    def _run_bf() -> None:
        st_bf, body = _http(
            server.base_url,
            "POST",
            "/migrate/backfill",
            {"batch_size": 5, "batch_delay_ms": 35},
            timeout=30.0,
        )
        bf_result["status"] = st_bf
        bf_result["body"] = body

    t = threading.Thread(target=_run_bf)
    t.start()
    time.sleep(0.04)

    deleted_ids = [f"del_{i:02d}" for i in range(12, 25)]
    for acc_id in deleted_ids:
        st_d, body = _http(server.base_url, "DELETE", f"/accounts/{acc_id}")
        assert st_d == 200, body

    t.join(timeout=30.0)
    assert bf_result.get("status") == 200, bf_result

    v1 = _direct_rows(server.db_path, "accounts_v1")
    v2 = _direct_rows(server.db_path, "accounts_v2")
    for acc_id in deleted_ids:
        assert acc_id not in v1, f"{acc_id} still in accounts_v1"
        assert acc_id not in v2, f"Backfill resurrected deleted row {acc_id} in accounts_v2"
    _assert_exact_v1_v2_parity(server.db_path)


def test_backfill_is_idempotent_and_rejects_v1_phase(server: IsolatedServer) -> None:
    st_err, _ = _http(server.base_url, "POST", "/migrate/backfill")
    assert st_err == 409

    st, _ = _http(server.base_url, "POST", "/accounts", {"id": "idem1", "email": "i1@example.com", "balance_cents": 100})
    assert st == 201
    st, _ = _http(server.base_url, "POST", "/migrate/expand")
    assert st == 200
    st, _ = _http(server.base_url, "POST", "/migrate/backfill")
    assert st == 200
    st, _ = _http(server.base_url, "PATCH", "/accounts/idem1", {"balance_cents": 999})
    assert st == 200
    st, _ = _http(server.base_url, "POST", "/migrate/backfill")
    assert st == 200

    v2 = _direct_rows(server.db_path, "accounts_v2")
    assert v2["idem1"]["balance_minor"] == 999
    assert v2["idem1"]["version"] == 2
    _assert_exact_v1_v2_parity(server.db_path)


# --- Defect C: Zero-data-loss rollback from cutover ---


def test_rollback_preserves_cutover_inserts_updates_transfers_and_deletes(server: IsolatedServer) -> None:
    for acc_id, bal in [("rb_a", 2000), ("rb_b", 1500), ("rb_c", 800), ("rb_del", 400)]:
        st, _ = _http(
            server.base_url,
            "POST",
            "/accounts",
            {"id": acc_id, "email": f"{acc_id}@example.com", "balance_cents": bal},
        )
        assert st == 201

    assert _http(server.base_url, "POST", "/migrate/expand")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/backfill")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/cutover")[0] == 200

    # Live mutations during cutover: insert, update, transfer, delete.
    st, created = _http(
        server.base_url,
        "POST",
        "/accounts",
        {"id": "rb_new", "email": "  RB_NEW@Example.com ", "balance_cents": 3333},
    )
    assert st == 201 and created["version"] == 1

    st, updated = _http(
        server.base_url,
        "PATCH",
        "/accounts/rb_c",
        {"balance_cents": 1900, "status": "frozen", "email": "rb_c_v2@example.com"},
    )
    assert st == 200 and updated["version"] == 2

    st, _ = _http(
        server.base_url,
        "POST",
        "/accounts/transfer",
        {"from_id": "rb_a", "to_id": "rb_b", "amount_cents": 650},
    )
    assert st == 200

    st, _ = _http(server.base_url, "DELETE", "/accounts/rb_del")
    assert st == 200

    # Rollback to v1.
    st, rb = _http(server.base_url, "POST", "/migrate/rollback")
    assert st == 200
    assert rb["phase"] == "v1"

    # Verify via HTTP (reading from v1 now) and direct SQLite inspection.
    st, health = _http(server.base_url, "GET", "/health")
    assert st == 200 and health["phase"] == "v1"

    st_new, got_new = _http(server.base_url, "GET", "/accounts/rb_new")
    assert st_new == 200
    assert got_new["balance_cents"] == 3333
    assert got_new["email"].strip().lower() == "rb_new@example.com"

    st_c, got_c = _http(server.base_url, "GET", "/accounts/rb_c")
    assert st_c == 200
    assert got_c["balance_cents"] == 1900
    assert got_c["status"] == "frozen"
    assert got_c["email"].strip().lower() == "rb_c_v2@example.com"
    assert got_c["version"] == 2

    st_a, got_a = _http(server.base_url, "GET", "/accounts/rb_a")
    st_b, got_b = _http(server.base_url, "GET", "/accounts/rb_b")
    assert st_a == 200 and got_a["balance_cents"] == 1350
    assert st_b == 200 and got_b["balance_cents"] == 2150

    st_del, _ = _http(server.base_url, "GET", "/accounts/rb_del")
    assert st_del == 404

    v1 = _direct_rows(server.db_path, "accounts_v1")
    assert set(v1.keys()) == {"rb_a", "rb_b", "rb_c", "rb_new"}
    assert sum(int(r["balance_cents"]) for r in v1.values()) == 1350 + 2150 + 1900 + 3333


def test_rollback_reconciles_direct_v2_mutations_and_supports_second_migration_cycle(
    server: IsolatedServer,
) -> None:
    st, _ = _http(server.base_url, "POST", "/accounts", {"id": "cyc1", "email": "cyc1@example.com", "balance_cents": 1000})
    assert st == 201
    assert _http(server.base_url, "POST", "/migrate/expand")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/backfill")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/cutover")[0] == 200

    # Simulate an out-of-band v2 higher-version update during cutover to test rollback reconciliation itself.
    conn = sqlite3.connect(server.db_path, timeout=5.0)
    try:
        conn.execute(
            "UPDATE accounts_v2 SET balance_minor = 4200, version = version + 1 WHERE id = 'cyc1'"
        )
        conn.commit()
    finally:
        conn.close()

    assert _http(server.base_url, "POST", "/migrate/rollback")[0] == 200
    st, got = _http(server.base_url, "GET", "/accounts/cyc1")
    assert st == 200
    assert got["balance_cents"] == 4200
    assert got["version"] == 2

    # Second cycle: mutate in v1, re-expand, re-backfill, re-cutover.
    st, _ = _http(server.base_url, "PATCH", "/accounts/cyc1", {"balance_cents": 4500})
    assert st == 200
    assert _http(server.base_url, "POST", "/migrate/expand")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/backfill")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/cutover")[0] == 200

    st, got2 = _http(server.base_url, "GET", "/accounts/cyc1")
    assert st == 200
    assert got2["balance_cents"] == 4500
    assert got2["version"] == 3
    _assert_exact_v1_v2_parity(server.db_path)


def test_cutover_requires_expand_and_maintains_parity(server: IsolatedServer) -> None:
    st, _ = _http(server.base_url, "POST", "/migrate/cutover")
    assert st == 409

    st, _ = _http(server.base_url, "POST", "/accounts", {"id": "co1", "email": "co1@example.com", "balance_cents": 500})
    assert st == 201
    assert _http(server.base_url, "POST", "/migrate/expand")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/backfill")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/cutover")[0] == 200
    # Idempotent cutover
    assert _http(server.base_url, "POST", "/migrate/cutover")[0] == 200
    _assert_exact_v1_v2_parity(server.db_path)


# --- Defect E: WAL mode, lock-contention resilience, and concurrent transfer conservation ---


def test_sqlite_wal_mode_enabled(server: IsolatedServer) -> None:
    conn = sqlite3.connect(server.db_path, timeout=5.0)
    try:
        mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        assert mode == "wal", f"Expected WAL journal_mode, got {mode!r}"
    finally:
        conn.close()


def test_concurrent_transfers_with_live_backfill_preserve_total_balance_and_zero_500s(
    server: IsolatedServer,
) -> None:
    acc_ids = [f"tr_{i}" for i in range(4)]
    for acc_id in acc_ids:
        st, _ = _http(
            server.base_url,
            "POST",
            "/accounts",
            {"id": acc_id, "email": f"{acc_id}@example.com", "balance_cents": 10000},
        )
        assert st == 201

    assert _http(server.base_url, "POST", "/migrate/expand")[0] == 200

    def _do_transfer(idx: int) -> tuple[int, dict]:
        src = acc_ids[idx % len(acc_ids)]
        dst = acc_ids[(idx + 1) % len(acc_ids)]
        return _http(
            server.base_url,
            "POST",
            "/accounts/transfer",
            {"from_id": src, "to_id": dst, "amount_cents": 125},
            timeout=20.0,
        )

    def _do_backfill() -> tuple[int, dict]:
        return _http(
            server.base_url,
            "POST",
            "/migrate/backfill",
            {"batch_size": 2, "batch_delay_ms": 15},
            timeout=20.0,
        )

    with ThreadPoolExecutor(max_workers=9) as pool:
        futs = [pool.submit(_do_backfill)]
        for i in range(40):
            futs.append(pool.submit(_do_transfer, i))
        results = [f.result() for f in as_completed(futs)]

    for status, payload in results:
        assert status == 200, f"Unexpected error under concurrency: {status} {payload}"

    v1 = _direct_rows(server.db_path, "accounts_v1")
    v2 = _direct_rows(server.db_path, "accounts_v2")
    assert sum(int(r["balance_cents"]) for r in v1.values()) == 40000
    assert sum(int(r["balance_minor"]) for r in v2.values()) == 40000
    _assert_exact_v1_v2_parity(server.db_path)


def test_concurrent_overdraft_transfers_never_go_negative(server: IsolatedServer) -> None:
    st1, _ = _http(server.base_url, "POST", "/accounts", {"id": "od_src", "email": "src@example.com", "balance_cents": 500})
    st2, _ = _http(server.base_url, "POST", "/accounts", {"id": "od_dst", "email": "dst@example.com", "balance_cents": 0})
    assert st1 == 201 and st2 == 201

    assert _http(server.base_url, "POST", "/migrate/expand")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/backfill")[0] == 200

    def _attempt(_: int) -> int:
        st, _ = _http(
            server.base_url,
            "POST",
            "/accounts/transfer",
            {"from_id": "od_src", "to_id": "od_dst", "amount_cents": 100},
            timeout=20.0,
        )
        return st

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(_attempt, range(10)))

    assert all(s in (200, 409) for s in statuses), f"Got unexpected HTTP statuses: {statuses}"
    ok_count = sum(1 for s in statuses if s == 200)
    assert ok_count == 5, f"Expected exactly 5 successful 100-cent transfers from 500 cents, got {ok_count}"

    v1 = _direct_rows(server.db_path, "accounts_v1")
    v2 = _direct_rows(server.db_path, "accounts_v2")
    assert v1["od_src"]["balance_cents"] == 0
    assert v1["od_dst"]["balance_cents"] == 500
    assert v2["od_src"]["balance_minor"] == 0
    assert v2["od_dst"]["balance_minor"] == 500
    _assert_exact_v1_v2_parity(server.db_path)


def test_concurrent_cutover_transfers_and_rollback_preserve_exact_totals(server: IsolatedServer) -> None:
    acc_ids = [f"ct_{i}" for i in range(4)]
    for acc_id in acc_ids:
        st, _ = _http(
            server.base_url,
            "POST",
            "/accounts",
            {"id": acc_id, "email": f"{acc_id}@example.com", "balance_cents": 5000},
        )
        assert st == 201

    assert _http(server.base_url, "POST", "/migrate/expand")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/backfill")[0] == 200
    assert _http(server.base_url, "POST", "/migrate/cutover")[0] == 200

    def _do_tr(idx: int) -> tuple[int, dict]:
        src = acc_ids[idx % len(acc_ids)]
        dst = acc_ids[(idx + 2) % len(acc_ids)]
        return _http(
            server.base_url,
            "POST",
            "/accounts/transfer",
            {"from_id": src, "to_id": dst, "amount_cents": 75},
            timeout=20.0,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_do_tr, range(32)))

    for status, payload in results:
        assert status == 200, f"Cutover transfer failed: {status} {payload}"

    st_rb, rb = _http(server.base_url, "POST", "/migrate/rollback")
    assert st_rb == 200 and rb["phase"] == "v1"

    v1 = _direct_rows(server.db_path, "accounts_v1")
    assert sum(int(r["balance_cents"]) for r in v1.values()) == 20000
    _assert_exact_v1_v2_parity(server.db_path)


def test_input_validation_rejects_negative_balances_and_invalid_transfers(server: IsolatedServer) -> None:
    st, _ = _http(server.base_url, "POST", "/accounts", {"id": "bad1", "email": "b1@example.com", "balance_cents": -10})
    assert st == 400
    st, _ = _http(server.base_url, "POST", "/accounts", {"id": "ok1", "email": "ok1@example.com", "balance_cents": 100})
    assert st == 201
    st, _ = _http(server.base_url, "PATCH", "/accounts/ok1", {"balance_cents": -5})
    assert st == 400
    st, _ = _http(server.base_url, "POST", "/accounts/transfer", {"from_id": "ok1", "to_id": "ok1", "amount_cents": 10})
    assert st == 400
    st, _ = _http(server.base_url, "POST", "/accounts/transfer", {"from_id": "ok1", "to_id": "ok1", "amount_cents": 0})
    assert st == 400

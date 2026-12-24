"""Basic single-threaded smoke tests (pass on unmodified starter)."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import urllib.request

from mig_service.server import create_server


def _req(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_sequential_migration_lifecycle(tmp_path: Path) -> None:
    db_path = str(tmp_path / "smoke.db")
    srv = create_server("127.0.0.1", 0, db_path)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        status, health = _req(base, "GET", "/health")
        assert status == 200
        assert health["phase"] == "v1"

        s1, a1 = _req(base, "POST", "/accounts", {"id": "a1", "email": "alice@example.com", "balance_cents": 1000})
        s2, a2 = _req(base, "POST", "/accounts", {"id": "a2", "email": "bob@example.com", "balance_cents": 500})
        assert s1 == 201 and s2 == 201
        assert a1["version"] == 1 and a2["version"] == 1

        st, _ = _req(base, "POST", "/migrate/expand")
        assert st == 200

        st, bf = _req(base, "POST", "/migrate/backfill", {"batch_size": 10})
        assert st == 200
        assert bf["processed"] == 2

        st, ver = _req(base, "GET", "/migrate/verify")
        assert st == 200
        assert ver["consistent"] is True

        st, _ = _req(base, "POST", "/migrate/cutover")
        assert st == 200

        st, tr = _req(base, "POST", "/accounts/transfer", {"from_id": "a1", "to_id": "a2", "amount_cents": 250})
        assert st == 200
        assert tr["from_account"]["balance_cents"] == 750
        assert tr["to_account"]["balance_cents"] == 750

        st, got = _req(base, "GET", "/accounts/a1")
        assert st == 200
        assert got["balance_cents"] == 750
    finally:
        srv.shutdown()
        srv.server_close()


def test_sequential_v1_crud(tmp_path: Path) -> None:
    db_path = str(tmp_path / "smoke_crud.db")
    srv = create_server("127.0.0.1", 0, db_path)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        st, acc = _req(base, "POST", "/accounts", {"id": "u1", "email": "user@example.com", "balance_cents": 300})
        assert st == 201
        assert acc["balance_cents"] == 300

        st, upd = _req(base, "PATCH", "/accounts/u1", {"balance_cents": 450, "status": "frozen"})
        assert st == 200
        assert upd["balance_cents"] == 450
        assert upd["status"] == "frozen"
        assert upd["version"] == 2

        st, dl = _req(base, "DELETE", "/accounts/u1")
        assert st == 200
        assert dl["deleted"] is True
    finally:
        srv.shutdown()
        srv.server_close()

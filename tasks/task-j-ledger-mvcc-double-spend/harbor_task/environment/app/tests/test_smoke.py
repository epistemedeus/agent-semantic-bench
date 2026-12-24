"""Sequential smoke tests for settlement_mvcc (pass out of the box on starter)."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
import pytest


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _request(base_url: str, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{base_url}{path}", data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


@pytest.fixture()
def live_server(tmp_path: Path):
    port = _free_port()
    db_path = tmp_path / "smoke.sqlite3"
    proc = subprocess.Popen(
        [sys.executable, "-m", "settlement_mvcc", "--host", "127.0.0.1", "--port", str(port), "--db", str(db_path)],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            status, _ = _request(base_url, "GET", "/health")
            if status == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        proc.terminate()
        raise RuntimeError("Server did not start in time")

    try:
        yield base_url
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_health_endpoint(live_server: str) -> None:
    status, body = _request(live_server, "GET", "/health")
    assert status == 200
    assert body["status"] == "ok"
    assert "USD" in body["rails"]
    assert "USDC" in body["rails"]
    assert "OUSD" in body["rails"]


def test_sequential_usd_deposit_and_settlement(live_server: str) -> None:
    s1, b1 = _request(
        live_server,
        "POST",
        "/v1/deposits",
        {"account_id": "acct_alpha", "asset": "USD", "amount": "100.00"},
        headers={"Idempotency-Key": "smoke-dep-1"},
    )
    assert s1 == 200
    assert b1["balance_minor"] == 10000

    s2, b2 = _request(
        live_server,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_alpha",
            "destination_account_id": "acct_beta",
            "asset": "USD",
            "amount": "25.50",
        },
        headers={"Idempotency-Key": "smoke-stl-1"},
    )
    assert s2 == 200
    assert b2["amount_minor"] == 2550
    assert b2["source_balance_minor"] == 7450
    assert b2["destination_balance_minor"] == 2550

    s3, bal = _request(live_server, "GET", "/v1/accounts/acct_alpha/balances")
    assert s3 == 200
    assert bal["balances"]["USD"]["minor_units"] == 7450
    assert bal["balances"]["USD"]["formatted"] == "74.50"


def test_sequential_idempotency_replay(live_server: str) -> None:
    _request(
        live_server,
        "POST",
        "/v1/deposits",
        {"account_id": "acct_seq", "asset": "USD", "amount": "50.00"},
    )
    payload = {
        "source_account_id": "acct_seq",
        "destination_account_id": "acct_recv",
        "asset": "USD",
        "amount": "10.00",
    }
    s1, b1 = _request(live_server, "POST", "/v1/settlements", payload, headers={"Idempotency-Key": "seq-idem-1"})
    s2, b2 = _request(live_server, "POST", "/v1/settlements", payload, headers={"Idempotency-Key": "seq-idem-1"})
    assert s1 == 200 and s2 == 200
    assert b1["settlement_id"] == b2["settlement_id"]
    assert b2["replayed"] is True

    _, bal = _request(live_server, "GET", "/v1/accounts/acct_seq/balances")
    assert bal["balances"]["USD"]["minor_units"] == 4000

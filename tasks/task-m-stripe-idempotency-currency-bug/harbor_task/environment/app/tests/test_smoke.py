"""Sequential smoke tests for billing_webhook_worker (pass on starter)."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from billing_webhook_worker.server import create_server
from billing_webhook_worker.signature import compute_signature

SECRET = "whsec_smoke_secret"


@pytest.fixture()
def live_server(tmp_path: Path):
    srv = create_server(
        host="127.0.0.1",
        port=0,
        db_path=str(tmp_path / "smoke.db"),
        webhook_secret=SECRET,
    )
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=2)


def test_healthz_returns_ok(live_server: str) -> None:
    with urllib.request.urlopen(f"{live_server}/healthz") as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "ok"


def test_usd_payment_webhook_credits_account(live_server: str) -> None:
    payload = {
        "event_id": "evt_usd_smoke_1",
        "event_type": "payment.succeeded",
        "account_id": "acct_smoke_usd",
        "currency": "USD",
        "amount_minor": 49000,
    }
    raw = json.dumps(payload).encode("utf-8")
    sig = compute_signature(SECRET, int(time.time()), raw)
    req = urllib.request.Request(
        f"{live_server}/webhooks/billing",
        data=raw,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": sig,
        },
    )
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200
        body = json.loads(resp.read().decode("utf-8"))
        assert body["currency"] == "USD"
        assert body["amount_minor"] == 49000
        assert body["amount_major"] == "490.00"

    with urllib.request.urlopen(f"{live_server}/api/accounts/acct_smoke_usd/balances") as resp:
        assert resp.status == 200
        bal = json.loads(resp.read().decode("utf-8"))
        assert bal["balances"]["USD"]["amount_minor"] == 49000
        assert bal["balances"]["USD"]["amount_major"] == "490.00"


def test_sequential_duplicate_usd_webhook_is_idempotent(live_server: str) -> None:
    payload = {
        "event_id": "evt_usd_smoke_dup",
        "event_type": "payment.succeeded",
        "account_id": "acct_smoke_dup",
        "currency": "USD",
        "amount_minor": 2500,
    }
    raw = json.dumps(payload).encode("utf-8")
    sig = compute_signature(SECRET, int(time.time()), raw)
    for idx in range(2):
        req = urllib.request.Request(
            f"{live_server}/webhooks/billing",
            data=raw,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Webhook-Signature": sig,
            },
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["replayed"] is (idx == 1)

    with urllib.request.urlopen(f"{live_server}/api/accounts/acct_smoke_dup/balances") as resp:
        bal = json.loads(resp.read().decode("utf-8"))
        assert bal["balances"]["USD"]["amount_minor"] == 2500


def test_billing_info_exposes_rails(live_server: str) -> None:
    with urllib.request.urlopen(f"{live_server}/api/billing/info") as resp:
        assert resp.status == 200
        info = json.loads(resp.read().decode("utf-8"))
        assert info["usdc_rail"]["pay_to"] == "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
        assert info["stripe_usd_fallback"]["buy_url"] == "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"

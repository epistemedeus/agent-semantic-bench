"""Starter smoke tests for the billing ledger server."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import threading
import time

import pytest

from billing_ledger.server import BillingHTTPServer

SECRET = "whsec_smoke_secret"


@pytest.fixture()
def live_server():
    server = BillingHTTPServer(("127.0.0.1", 0), webhook_secret=SECRET, audit_delay_sec=0.0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield ("127.0.0.1", port)
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def _sign(raw_body: bytes, secret: str = SECRET, ts: int | None = None) -> str:
    timestamp = int(time.time()) if ts is None else ts
    sig = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.".encode("ascii") + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return f"t={timestamp},v1={sig}"


def _post_webhook(addr: tuple[str, int], payload: dict, sig: str | None = None) -> tuple[int, dict]:
    raw = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if sig is not None:
        headers["Billing-Signature"] = sig
    conn = http.client.HTTPConnection(addr[0], addr[1], timeout=5)
    conn.request("POST", "/webhooks/billing", body=raw, headers=headers)
    resp = conn.getresponse()
    body = json.loads(resp.read().decode("utf-8"))
    conn.close()
    return resp.status, body


def _get_json(addr: tuple[str, int], path: str) -> tuple[int, dict]:
    conn = http.client.HTTPConnection(addr[0], addr[1], timeout=5)
    conn.request("GET", path)
    resp = conn.getresponse()
    body = json.loads(resp.read().decode("utf-8"))
    conn.close()
    return resp.status, body


def test_health(live_server):
    status, body = _get_json(live_server, "/health")
    assert status == 200
    assert body == {"status": "ok"}


def test_signed_usd_charge_and_refund(live_server):
    charge_evt = {
        "event_id": "evt_smoke_charge_1",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_smoke_1",
            "merchant_id": "m_smoke",
            "currency": "USD",
            "amount_decimal": "50.00",
        },
    }
    raw = json.dumps(charge_evt).encode("utf-8")
    status, body = _post_webhook(live_server, charge_evt, _sign(raw))
    assert status == 200
    assert body["status"] == "processed"

    # Sequential duplicate is ignored
    status, dup = _post_webhook(live_server, charge_evt, _sign(raw))
    assert status == 200
    assert dup["status"] == "duplicate"

    refund_evt = {
        "event_id": "evt_smoke_refund_1",
        "type": "refund.created",
        "data": {
            "refund_id": "re_smoke_1",
            "charge_id": "ch_smoke_1",
            "amount_decimal": "20.00",
        },
    }
    raw_ref = json.dumps(refund_evt).encode("utf-8")
    status, body = _post_webhook(live_server, refund_evt, _sign(raw_ref))
    assert status == 200
    assert body["status"] == "processed"

    status, bal = _get_json(live_server, "/accounts/m_smoke/balance")
    assert status == 200
    assert bal["balances"]["USD"]["available_minor"] == 3000
    assert bal["balances"]["USD"]["available_decimal"] == "30.00"


def test_invalid_signature_rejected(live_server):
    evt = {
        "event_id": "evt_smoke_bad_sig",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_bad",
            "merchant_id": "m_smoke",
            "currency": "USD",
            "amount_decimal": "10.00",
        },
    }
    raw = json.dumps(evt).encode("utf-8")
    status, _ = _post_webhook(live_server, evt, _sign(raw, secret="wrong_secret"))
    assert status == 401

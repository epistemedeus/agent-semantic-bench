"""Baseline smoke tests for x402_guard (must pass out of the box)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import threading
import time
from typing import Any

import pytest

from x402_guard.server import ServerConfig, create_server

PAYEE = "0x71C7656EC7ab88b098defB751B7401B5f6d8976F"
FACILITATOR_SECRET = "smoke-facilitator-secret"
QUOTE_SECRET = "smoke-quote-secret"
ADMIN_TOKEN = "smoke-admin-token"


def _sign_receipt(
    tx_hash: str,
    quote: dict[str, Any],
    amount_atomic: Any,
    payee: str = PAYEE,
    asset: str = "USDC",
    timestamp: int | None = None,
) -> dict[str, Any]:
    ts = int(time.time()) if timestamp is None else timestamp
    msg = (
        f"{tx_hash}|{quote['quote_id']}|{quote['resource']}|"
        f"{amount_atomic}|{payee.lower()}|{asset}|{ts}"
    )
    sig = hmac.new(
        FACILITATOR_SECRET.encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return {
        "tx_hash": tx_hash,
        "quote_id": quote["quote_id"],
        "resource": quote["resource"],
        "amount_atomic": amount_atomic,
        "payee": payee,
        "asset": asset,
        "timestamp": ts,
        "quote": quote,
        "signature": sig,
    }


def _http_json(
    port: int,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdrs = dict(headers or {})
    raw_body = None
    if body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=raw_body, headers=hdrs)
    resp = conn.getresponse()
    raw = resp.read().decode("utf-8")
    conn.close()
    return resp.status, json.loads(raw) if raw else {}


@pytest.fixture()
def running_port() -> int:
    srv = create_server(
        ServerConfig(
            host="127.0.0.1",
            port=0,
            payee=PAYEE,
            facilitator_secret=FACILITATOR_SECRET,
            quote_secret=QUOTE_SECRET,
            admin_token=ADMIN_TOKEN,
        )
    )
    port = int(srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield port
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


def test_health_endpoint(running_port: int) -> None:
    status, data = _http_json(running_port, "GET", "/health")
    assert status == 200
    assert data["status"] == "ok"
    assert data["asset"] == "USDC"
    assert data["decimals"] == 6


def test_unpaid_request_returns_402_with_quote(running_port: int) -> None:
    status, data = _http_json(running_port, "GET", "/api/v1/quote-feed")
    assert status == 402
    assert data["error"] == "payment_required"
    quote = data["quote"]
    assert quote["resource"] == "/api/v1/quote-feed"
    assert quote["price_atomic"] == 50000
    assert quote["price_version"] == 1
    assert quote["payee"] == PAYEE


def test_valid_payment_unlocks_endpoint(running_port: int) -> None:
    status, data = _http_json(running_port, "GET", "/api/v1/quote-feed")
    assert status == 402
    quote = data["quote"]

    receipt = _sign_receipt("0x" + "11" * 32, quote, 50000)
    encoded = base64.urlsafe_b64encode(json.dumps(receipt).encode("utf-8")).decode("ascii")
    status2, data2 = _http_json(
        running_port,
        "GET",
        "/api/v1/quote-feed",
        headers={"X-Payment-Receipt": encoded},
    )
    assert status2 == 200
    assert data2["endpoint"] == "/api/v1/quote-feed"
    assert data2["paid_atomic"] == 50000


def test_admin_price_update(running_port: int) -> None:
    status, data = _http_json(
        running_port,
        "POST",
        "/admin/price",
        body={"resource": "/api/v1/quote-feed", "price_atomic": 75000},
        headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
    )
    assert status == 200
    assert data["resource"] == "/api/v1/quote-feed"
    assert data["price_atomic"] == 75000
    assert data["price_version"] == 2

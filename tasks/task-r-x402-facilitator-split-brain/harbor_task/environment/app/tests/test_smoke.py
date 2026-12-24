"""Basic smoke tests that pass on the unmodified starter repository."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time

from x402_splitbrain.config import (
    BASE_CANONICAL_CHAIN,
    BASE_TREASURY_PAY_TO,
    BASE_USDC_CONTRACT,
    DEFAULT_SIGNING_SECRET,
    GatewayConfig,
)
from x402_splitbrain.server import SplitBrainGatewayApp


def _sign_v2(
    *,
    chain: str,
    asset_contract: str,
    pay_to: str,
    payer: str,
    amount_atomic: int,
    nonce: str,
    valid_before: int,
) -> str:
    msg = (
        f"x402-auth-v2|{chain}|{asset_contract}|{pay_to}|{payer}|{amount_atomic}|{nonce}|{valid_before}"
    ).encode("utf-8")
    return hmac.new(DEFAULT_SIGNING_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def test_healthz_returns_ok() -> None:
    app = SplitBrainGatewayApp(GatewayConfig(db_path=":memory:"))
    try:
        status, _, body = asyncio.run(app.handle_request("GET", "/healthz", {}, b""))
        assert status == 200
        assert body["status"] == "ok"
    finally:
        app.close()


def test_initial_402_includes_bazaar_and_stripe_fallback() -> None:
    app = SplitBrainGatewayApp(GatewayConfig(db_path=":memory:"))
    try:
        status, headers, body = asyncio.run(
            app.handle_request(
                "POST",
                "/api/v1/audit/scan",
                {},
                json.dumps({"target": "https://api.example.com/mcp"}).encode("utf-8"),
            )
        )
        assert status == 402
        assert "PAYMENT-REQUIRED" in headers
        v2 = json.loads(base64.b64decode(headers["PAYMENT-REQUIRED"]).decode("utf-8"))
        assert v2["x402Version"] == 2
        assert "bazaar" in v2.get("extensions", {})
        assert body["card_fallback"]["buy_url"] == "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
    finally:
        app.close()


def test_single_sequential_base_usdc_payment_succeeds() -> None:
    app = SplitBrainGatewayApp(GatewayConfig(db_path=":memory:"))
    try:
        payer = "0x111122223333444455556666777788889999AaBb"
        nonce = "smoke-nonce-001"
        valid_before = int(time.time()) + 300
        sig = _sign_v2(
            chain=BASE_CANONICAL_CHAIN,
            asset_contract=BASE_USDC_CONTRACT,
            pay_to=BASE_TREASURY_PAY_TO.lower(),
            payer=payer.lower(),
            amount_atomic=250000,
            nonce=nonce,
            valid_before=valid_before,
        )
        # Note: starter checks raw casing, oracle checks canonical lower casing;
        # use lowercase for both in smoke so smoke passes on both starter and oracle!
        payer_low = payer.lower()
        pay_to_low = BASE_TREASURY_PAY_TO.lower()
        payment = {
            "x402Version": 2,
            "scheme": "exact",
            "network": BASE_CANONICAL_CHAIN,
            "asset": BASE_USDC_CONTRACT,
            "payload": {
                "signature": sig,
                "authorization": {
                    "from": payer_low,
                    "to": pay_to_low,
                    "asset": BASE_USDC_CONTRACT,
                    "value": "250000",
                    "nonce": nonce,
                    "validBefore": str(valid_before),
                },
            },
        }
        hdr = base64.b64encode(json.dumps(payment).encode("utf-8")).decode("ascii")
        status, headers, body = asyncio.run(
            app.handle_request(
                "POST",
                "/api/v1/audit/scan",
                {"payment-signature": hdr, "idempotency-key": "smoke-key-1"},
                json.dumps({"target": "https://api.example.com/mcp"}).encode("utf-8"),
            )
        )
        assert status == 200, f"Unexpected status {status}: {body}"
        assert "PAYMENT-RESPONSE" in headers
        assert body["target"] == "https://api.example.com/mcp"
    finally:
        app.close()


def test_stripe_usd_credit_smoke() -> None:
    app = SplitBrainGatewayApp(GatewayConfig(db_path=":memory:"))
    try:
        status, _, body = asyncio.run(
            app.handle_request(
                "POST",
                "/api/v1/stripe/credit",
                {"idempotency-key": "stripe-smoke-1"},
                json.dumps({"amount_cents": 49000}).encode("utf-8"),
            )
        )
        assert status == 200
        assert body["amount_cents"] == 49000
    finally:
        app.close()

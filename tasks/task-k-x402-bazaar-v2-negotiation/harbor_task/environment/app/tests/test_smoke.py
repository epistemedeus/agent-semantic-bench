"""Starter smoke tests for x402_bazaar (must pass out of the box)."""

from __future__ import annotations

import base64
import json
import threading
import time
import urllib.error
import urllib.request

from x402_bazaar.bazaar import BASE_USDC_CONTRACT, TREASURY_PAY_TO
from x402_bazaar.eip712 import canonical_domain, sign_transfer_authorization
from x402_bazaar.server import create_server


def _start_server():
    srv = create_server("127.0.0.1", 0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}"


def _request(url: str, method: str = "GET", headers: dict[str, str] | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers.items()), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers.items()), json.loads(err.read().decode("utf-8"))


def test_health_and_metrics_available() -> None:
    srv, base = _start_server()
    try:
        status, _, body = _request(f"{base}/health")
        assert status == 200
        assert body["status"] == "ok"

        m_status, _, m_body = _request(f"{base}/api/metrics")
        assert m_status == 200
        assert "external_requests" in m_body
    finally:
        srv.shutdown()
        srv.server_close()


def test_unpaid_audit_and_report_return_402_with_treasury() -> None:
    srv, base = _start_server()
    try:
        status, headers, body = _request(
            f"{base}/api/v2/audit",
            method="POST",
            body={"target_url": "https://example.com/mcp"},
        )
        assert status == 402
        lowered = {k.lower(): v for k, v in headers.items()}
        assert "payment-required" in lowered
        assert body["accepts"][0]["payTo"] == TREASURY_PAY_TO
        assert body["accepts"][0]["asset"] == BASE_USDC_CONTRACT

        r_status, _, r_body = _request(f"{base}/api/v2/report?report_id=rep_smoke")
        assert r_status == 402
        assert r_body["accepts"][0]["payTo"] == TREASURY_PAY_TO
    finally:
        srv.shutdown()
        srv.server_close()


def test_valid_signed_v2_payment_succeeds() -> None:
    srv, base = _start_server()
    try:
        now = int(time.time())
        auth = {
            "from": "0x111122223333444455556666777788889999AaBb",
            "to": TREASURY_PAY_TO,
            "value": "500000",
            "validAfter": str(now - 30),
            "validBefore": str(now + 300),
            "nonce": "0x" + "1a" * 32,
        }
        sig = sign_transfer_authorization(auth, domain=canonical_domain())
        payment_obj = {
            "x402Version": 2,
            "scheme": "exact",
            "network": "eip155:8453",
            "payload": {
                "signature": sig,
                "authorization": auth,
                "domain": canonical_domain(),
            },
        }
        encoded = base64.b64encode(json.dumps(payment_obj).encode("utf-8")).decode("ascii")
        status, _, body = _request(
            f"{base}/api/v2/audit",
            method="POST",
            headers={"PAYMENT-SIGNATURE": encoded},
            body={"target_url": "https://example.com/mcp"},
        )
        assert status == 200
        assert body["status"] == "verified"
    finally:
        srv.shutdown()
        srv.server_close()

"""Isolated hidden adversarial verifier for Task K (x402 Bazaar v2 Negotiation).

NEVER imports candidate modules into the verifier process. Launches candidate server
inside a separate Python -I -S subprocess bound to an ephemeral 127.0.0.1 port.
"""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

import pytest

TREASURY_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_CHAIN_ID = 8453
STRIPE_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
STRIPE_OFFERS_URL = "https://samedaydesk.com/#offers"
SIGNER_SECRET = b"x402-bazaar-v2-base-usdc-eip712-signer-key-2026"

PAYER_A = "0x111122223333444455556666777788889999AaBb"
PAYER_B = "0x222233334444555566667777888899990000CcDd"
WRONG_PAYEE = "0x999988887777666655554444333322221111EeFf"

EIP712_DOMAIN_TYPEHASH = hashlib.sha256(
    b"EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
).digest()
TRANSFER_AUTH_TYPEHASH = hashlib.sha256(
    b"TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)"
).digest()

_NONCE_COUNTER = 1000


def _next_nonce() -> str:
    global _NONCE_COUNTER
    _NONCE_COUNTER += 1
    return "0x" + hashlib.sha256(f"taskk-nonce-{_NONCE_COUNTER}".encode("utf-8")).hexdigest()


def _canonical_domain() -> dict[str, Any]:
    return {
        "name": "USD Coin",
        "version": "2",
        "chainId": BASE_CHAIN_ID,
        "verifyingContract": BASE_USDC_CONTRACT,
    }


def _sign_auth(auth: dict[str, Any], domain: dict[str, Any] | None = None) -> str:
    dom = domain or _canonical_domain()
    name_h = hashlib.sha256(str(dom["name"]).encode("utf-8")).digest()
    ver_h = hashlib.sha256(str(dom["version"]).encode("utf-8")).digest()
    cid_b = int(dom["chainId"]).to_bytes(32, "big")
    contract_b = b"\x00" * 12 + bytes.fromhex(str(dom["verifyingContract"])[2:])
    dom_sep = hashlib.sha256(EIP712_DOMAIN_TYPEHASH + name_h + ver_h + cid_b + contract_b).digest()

    from_b = b"\x00" * 12 + bytes.fromhex(str(auth["from"])[2:])
    to_b = b"\x00" * 12 + bytes.fromhex(str(auth["to"])[2:])
    val_b = int(auth["value"]).to_bytes(32, "big")
    after_b = int(auth["validAfter"]).to_bytes(32, "big")
    before_b = int(auth["validBefore"]).to_bytes(32, "big")
    nonce_b = bytes.fromhex(str(auth["nonce"])[2:])
    struct_h = hashlib.sha256(
        TRANSFER_AUTH_TYPEHASH + from_b + to_b + val_b + after_b + before_b + nonce_b
    ).digest()

    digest = hashlib.sha256(b"\x19\x01" + dom_sep + struct_h).digest()
    payer_tag = str(auth["from"]).lower().encode("ascii")
    r_b = hmac.new(SIGNER_SECRET, b"r:" + digest + payer_tag, hashlib.sha256).digest()
    s_b = hmac.new(SIGNER_SECRET, b"s:" + digest + payer_tag, hashlib.sha256).digest()
    v_b = 27 + (r_b[0] & 1)
    return "0x" + (r_b + s_b + bytes([v_b])).hex()


def _make_auth(
    value: Any = "500000",
    payer: str = PAYER_A,
    payee: str = TREASURY_PAY_TO,
    valid_after_offset: int = -30,
    valid_before_offset: int = 300,
    nonce: str | None = None,
) -> dict[str, Any]:
    now = int(time.time())
    return {
        "from": payer,
        "to": payee,
        "value": value,
        "validAfter": str(now + valid_after_offset),
        "validBefore": str(now + valid_before_offset),
        "nonce": nonce or _next_nonce(),
    }


_AUTO_SIGN = object()


def _make_payment_payload(
    auth: dict[str, Any],
    version: int = 2,
    network: str | None = None,
    domain: dict[str, Any] | None = None,
    signature: Any = _AUTO_SIGN,
) -> dict[str, Any]:
    dom = domain or _canonical_domain()
    sig = _sign_auth(auth, domain=dom) if signature is _AUTO_SIGN else signature
    net = network if network is not None else ("eip155:8453" if version == 2 else "base")
    return {
        "x402Version": version,
        "scheme": "exact",
        "network": net,
        "payload": {
            "signature": sig,
            "authorization": auth,
            "domain": dom,
        },
    }


def _encode_b64(obj: Any) -> str:
    return base64.b64encode(json.dumps(obj).encode("utf-8")).decode("ascii")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, str], dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, json.loads(raw)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, {k.lower(): v for k, v in err.headers.items()}, json.loads(raw)


def _assert_full_402_contract(
    status: int,
    headers: dict[str, str],
    body: dict[str, Any],
    expected_atomic: str,
    expected_method: str,
) -> None:
    assert status == 402, f"Expected 402, got {status}: {body}"

    # 1. x402 v2 PAYMENT-REQUIRED base64 header with extensions.bazaar
    assert "payment-required" in headers, f"Missing PAYMENT-REQUIRED header: {headers}"
    decoded = json.loads(base64.b64decode(headers["payment-required"].encode("ascii"), validate=True).decode("utf-8"))
    assert decoded["x402Version"] == 2
    assert isinstance(decoded.get("resource"), dict)
    assert decoded["resource"].get("url")
    accepts_v2 = decoded.get("accepts", [])
    assert isinstance(accepts_v2, list) and len(accepts_v2) >= 1
    acc2 = accepts_v2[0]
    assert acc2["scheme"] == "exact"
    assert acc2["network"] == "eip155:8453"
    assert acc2["asset"] == BASE_USDC_CONTRACT
    assert acc2["payTo"] == TREASURY_PAY_TO
    assert str(acc2["amount"]) == expected_atomic

    bazaar = decoded.get("extensions", {}).get("bazaar")
    assert isinstance(bazaar, dict), f"Missing extensions.bazaar: {decoded}"
    info = bazaar.get("info")
    schema = bazaar.get("schema")
    assert isinstance(info, dict) and isinstance(info.get("input"), dict) and isinstance(info.get("output"), dict)
    assert info["input"].get("method") == expected_method
    assert isinstance(schema, dict) and isinstance(schema.get("input"), dict) and isinstance(schema.get("output"), dict)

    # 2. x402 v1 outputSchema.input in JSON body for PayAI Bazaar compatibility
    assert body.get("x402Version") == 1
    accepts_v1 = body.get("accepts", [])
    assert isinstance(accepts_v1, list) and len(accepts_v1) >= 1
    acc1 = accepts_v1[0]
    assert acc1["scheme"] == "exact"
    assert acc1["network"] == "base"
    assert acc1["asset"] == BASE_USDC_CONTRACT
    assert acc1["payTo"] == TREASURY_PAY_TO
    assert str(acc1["maxAmountRequired"]) == expected_atomic
    out_schema = acc1.get("outputSchema")
    assert isinstance(out_schema, dict) and isinstance(out_schema.get("input"), dict)
    assert out_schema["input"].get("method") == expected_method

    # 3. Separate Stripe USD card fallback (strictly separate from USDC atomic units)
    fallback = body.get("card_fallback")
    assert isinstance(fallback, dict), f"Missing card_fallback: {body}"
    assert fallback.get("currency") == "USD"
    assert fallback.get("buy_url") == STRIPE_BUY_URL
    assert fallback.get("offers_url") == STRIPE_OFFERS_URL
    assert str(acc1["maxAmountRequired"]) != str(fallback.get("amount_usd"))


@pytest.fixture(scope="module")
def server_url() -> str:
    app_dir = os.environ["X402_APP_DIR"]
    port = _free_port()
    launcher = (
        "import sys; "
        "sys.path.insert(0, sys.argv[1]); "
        "from x402_bazaar.server import create_server; "
        "srv = create_server('127.0.0.1', int(sys.argv[2])); "
        "srv.serve_forever()"
    )
    child_env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", launcher, app_dir, str(port)],
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"Server exited early: stdout={out!r} stderr={err!r}")
        try:
            st, _, _ = _http(f"{base}/health")
            if st == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.05)
    if not ready:
        proc.terminate()
        raise RuntimeError("Candidate server failed to start within 10s")
    try:
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


# --- Group 1: Initial & Retry 402 Metadata Preservation ---


def test_initial_402_audit_full_metadata(server_url: str) -> None:
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_initial_402_report_full_metadata(server_url: str) -> None:
    st, hdrs, body = _http(
        f"{server_url}/api/v2/report?report_id=rep_init",
        method="GET",
        headers={"X-Pilot-QA": "1"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="250000", expected_method="GET")


def test_retry_402_malformed_base64_on_audit_preserves_bazaar(server_url: str) -> None:
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": "!!!not-base64!!!", "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_retry_402_malformed_base64_on_report_preserves_bazaar(server_url: str) -> None:
    st, hdrs, body = _http(
        f"{server_url}/api/v2/report?report_id=rep_retry",
        method="GET",
        headers={"PAYMENT-SIGNATURE": "!!!not-base64!!!", "X-Pilot-QA": "1"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="250000", expected_method="GET")


def test_retry_402_bad_signature_preserves_bazaar(server_url: str) -> None:
    auth = _make_auth(value="500000")
    payload = _make_payment_payload(auth, version=2, signature="0x" + "ab" * 64 + "1b")
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_retry_402_v1_header_failure_preserves_bazaar(server_url: str) -> None:
    auth = _make_auth(value="250000")
    payload = _make_payment_payload(auth, version=1, signature="0x" + "cd" * 64 + "1b")
    st, hdrs, body = _http(
        f"{server_url}/api/v2/report?report_id=rep_v1fail",
        method="GET",
        headers={"X-PAYMENT": _encode_b64(payload), "X-Pilot-QA": "1"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="250000", expected_method="GET")


def test_retry_402_underpaid_preserves_bazaar(server_url: str) -> None:
    auth = _make_auth(value="499999")
    payload = _make_payment_payload(auth, version=2)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_retry_402_expired_preserves_bazaar(server_url: str) -> None:
    auth = _make_auth(value="500000", valid_after_offset=-600, valid_before_offset=-10)
    payload = _make_payment_payload(auth, version=2)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


# --- Group 2: Fail-Closed Signature, Domain, Payee, Units & Time Validation ---


@pytest.mark.parametrize(
    "bad_header",
    [
        "",
        "   ",
        "not-base64-@@@",
        base64.b64encode(b"not-json").decode("ascii"),
        base64.b64encode(b"[]").decode("ascii"),
        base64.b64encode(b"{}").decode("ascii"),
    ],
)
def test_malformed_headers_never_return_200(server_url: str, bad_header: str) -> None:
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": bad_header, "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


@pytest.mark.parametrize(
    "bad_sig",
    [
        "",
        "0x",
        "0xdeadbeef",
        "not-hex-prefixed",
        "0x" + "zz" * 65,
        "0x" + "aa" * 64,
        "0x" + "aa" * 66,
        "0x" + "aa" * 64 + "00",
        "0x" + "aa" * 64 + "19",
        "0x" + "aa" * 64 + "1d",
        12345,
        None,
    ],
)
def test_malformed_signatures_rejected_on_merchant_and_facilitator(server_url: str, bad_sig: Any) -> None:
    auth = _make_auth(value="500000")
    payload = _make_payment_payload(auth, version=2, signature=bad_sig)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")

    vst, _, vbody = _http(
        f"{server_url}/facilitator/verify",
        method="POST",
        body={
            "paymentPayload": payload,
            "paymentRequirements": {"amount": "500000"},
        },
    )
    assert vst == 200
    assert vbody.get("isValid") is False


def test_single_bit_tampered_signature_rejected(server_url: str) -> None:
    auth = _make_auth(value="500000")
    sig = _sign_auth(auth)
    flipped_char = "0" if sig[2] != "0" else "1"
    bad_sig = "0x" + flipped_char + sig[3:]
    payload = _make_payment_payload(auth, version=2, signature=bad_sig)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_tampered_value_after_signing_rejected(server_url: str) -> None:
    auth = _make_auth(value="500000")
    sig = _sign_auth(auth)
    auth["value"] = "600000"
    payload = _make_payment_payload(auth, version=2, signature=sig)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_tampered_nonce_after_signing_rejected(server_url: str) -> None:
    auth = _make_auth(value="500000")
    sig = _sign_auth(auth)
    auth["nonce"] = _next_nonce()
    payload = _make_payment_payload(auth, version=2, signature=sig)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_wrong_pay_to_validly_signed_rejected(server_url: str) -> None:
    auth = _make_auth(value="500000", payee=WRONG_PAYEE)
    payload = _make_payment_payload(auth, version=2)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_wrong_eip712_chain_id_rejected(server_url: str) -> None:
    wrong_domain = {
        "name": "USD Coin",
        "version": "2",
        "chainId": 84532,
        "verifyingContract": BASE_USDC_CONTRACT,
    }
    auth = _make_auth(value="500000")
    payload = _make_payment_payload(auth, version=2, domain=wrong_domain)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_wrong_eip712_verifying_contract_rejected(server_url: str) -> None:
    wrong_domain = {
        "name": "USD Coin",
        "version": "2",
        "chainId": BASE_CHAIN_ID,
        "verifyingContract": WRONG_PAYEE,
    }
    auth = _make_auth(value="500000")
    payload = _make_payment_payload(auth, version=2, domain=wrong_domain)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


@pytest.mark.parametrize("bad_value", ["500000.0", 500000.0, "0500000", "-500000", True, "5e5"])
def test_non_canonical_atomic_unit_values_rejected(server_url: str, bad_value: Any) -> None:
    auth = _make_auth(value="500000")
    sig = _sign_auth(auth)
    auth["value"] = bad_value
    payload = _make_payment_payload(auth, version=2, signature=sig)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


def test_future_valid_after_rejected(server_url: str) -> None:
    auth = _make_auth(value="500000", valid_after_offset=120, valid_before_offset=600)
    payload = _make_payment_payload(auth, version=2)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st, hdrs, body, expected_atomic="500000", expected_method="POST")


# --- Group 3: Protocol Negotiation, Cross-Version Nonce Replay & PAYMENT-RESPONSE ---


def test_valid_v2_payment_returns_200_with_payment_response(server_url: str) -> None:
    auth = _make_auth(value="500000", payer=PAYER_A)
    payload = _make_payment_payload(auth, version=2)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    assert st == 200
    assert body["status"] == "verified"
    assert "payment-response" in hdrs
    receipt = json.loads(base64.b64decode(hdrs["payment-response"].encode("ascii"), validate=True).decode("utf-8"))
    assert receipt["success"] is True
    assert receipt["payer"].lower() == PAYER_A.lower()
    assert receipt["payTo"] == TREASURY_PAY_TO
    assert receipt["network"] == "eip155:8453"
    assert receipt["asset"] == BASE_USDC_CONTRACT
    assert str(receipt["amount"]) == "500000"
    assert receipt["nonce"] == auth["nonce"]
    assert str(receipt["transaction"]).startswith("0x")


def test_valid_v1_payment_returns_200_with_payment_response(server_url: str) -> None:
    auth = _make_auth(value="250000", payer=PAYER_B)
    payload = _make_payment_payload(auth, version=1)
    st, hdrs, body = _http(
        f"{server_url}/api/v2/report?report_id=rep_v1_ok",
        method="GET",
        headers={"X-PAYMENT": _encode_b64(payload), "X-Pilot-QA": "1"},
    )
    assert st == 200
    assert body["ready"] is True
    assert "payment-response" in hdrs
    receipt = json.loads(base64.b64decode(hdrs["payment-response"].encode("ascii"), validate=True).decode("utf-8"))
    assert receipt["success"] is True
    assert receipt["network"] == "base"
    assert receipt["payTo"] == TREASURY_PAY_TO
    assert str(receipt["amount"]) == "250000"


def test_header_network_mismatch_rejected(server_url: str) -> None:
    auth1 = _make_auth(value="500000")
    # Sending v1 network="base" in v2 PAYMENT-SIGNATURE header
    p1 = _make_payment_payload(auth1, version=2, network="base")
    st1, hdrs1, body1 = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(p1), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st1, hdrs1, body1, expected_atomic="500000", expected_method="POST")

    auth2 = _make_auth(value="250000")
    # Sending v2 network="eip155:8453" in v1 X-PAYMENT header
    p2 = _make_payment_payload(auth2, version=1, network="eip155:8453")
    st2, hdrs2, body2 = _http(
        f"{server_url}/api/v2/report?report_id=rep_mismatch",
        method="GET",
        headers={"X-PAYMENT": _encode_b64(p2), "X-Pilot-QA": "1"},
    )
    _assert_full_402_contract(st2, hdrs2, body2, expected_atomic="250000", expected_method="GET")


def test_cross_version_nonce_replay_v2_to_v1_blocked(server_url: str) -> None:
    auth = _make_auth(value="500000", payer=PAYER_A)
    sig = _sign_auth(auth)
    p_v2 = _make_payment_payload(auth, version=2, signature=sig)
    p_v1 = _make_payment_payload(auth, version=1, signature=sig)

    st1, _, _ = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(p_v2), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    assert st1 == 200

    st2, hdrs2, body2 = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"X-PAYMENT": _encode_b64(p_v1), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st2, hdrs2, body2, expected_atomic="500000", expected_method="POST")


def test_cross_version_nonce_replay_v1_to_v2_and_cross_endpoint_blocked(server_url: str) -> None:
    auth = _make_auth(value="500000", payer=PAYER_B)
    sig = _sign_auth(auth)
    p_v1 = _make_payment_payload(auth, version=1, signature=sig)
    p_v2 = _make_payment_payload(auth, version=2, signature=sig)

    st1, _, _ = _http(
        f"{server_url}/api/v2/report?report_id=rep_first",
        method="GET",
        headers={"X-PAYMENT": _encode_b64(p_v1), "X-Pilot-QA": "1"},
    )
    assert st1 == 200

    st2, hdrs2, body2 = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(p_v2), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st2, hdrs2, body2, expected_atomic="500000", expected_method="POST")


def test_facilitator_settle_shares_nonce_registry_with_merchant(server_url: str) -> None:
    auth = _make_auth(value="500000", payer=PAYER_A)
    payload = _make_payment_payload(auth, version=2)
    st1, _, sbody = _http(
        f"{server_url}/facilitator/settle",
        method="POST",
        body={"paymentPayload": payload, "paymentRequirements": {"amount": "500000"}},
    )
    assert st1 == 200
    assert sbody["success"] is True

    st2, hdrs2, body2 = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(payload), "X-Pilot-QA": "1"},
        body={"target_url": "https://example.com/mcp"},
    )
    _assert_full_402_contract(st2, hdrs2, body2, expected_atomic="500000", expected_method="POST")


def test_concurrent_replay_only_one_succeeds(server_url: str) -> None:
    auth = _make_auth(value="500000", payer=PAYER_A)
    payload = _make_payment_payload(auth, version=2)
    hdr_val = _encode_b64(payload)

    def _fire(_: int) -> int:
        st, _, _ = _http(
            f"{server_url}/api/v2/audit",
            method="POST",
            headers={"PAYMENT-SIGNATURE": hdr_val, "X-Pilot-QA": "1"},
            body={"target_url": "https://example.com/mcp"},
        )
        return st

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_fire, range(8)))

    assert results.count(200) == 1, f"Expected exactly 1 success, got {results}"
    assert results.count(402) == 7, f"Expected 7 rejections, got {results}"


# --- Group 4: /api/metrics X-Pilot-QA: 1 Exclusion ---


def test_metrics_excludes_pilot_qa_header_and_counts_external(server_url: str) -> None:
    _, _, before = _http(f"{server_url}/api/metrics")
    assert before["external_requests"] == 0, f"QA requests leaked into metrics: {before}"
    assert before["challenges_402"] == 0
    assert before["settled_200"] == 0

    # Send QA-tagged unpaid and paid traffic (mixed header casing)
    _http(f"{server_url}/api/v2/report?report_id=qa1", headers={"x-pilot-qa": "1"})
    qa_auth = _make_auth(value="250000", payer=PAYER_A)
    qa_payload = _make_payment_payload(qa_auth, version=2)
    st_qa, _, _ = _http(
        f"{server_url}/api/v2/report?report_id=qa2",
        headers={"PAYMENT-SIGNATURE": _encode_b64(qa_payload), "X-Pilot-QA": " 1 "},
    )
    assert st_qa == 200

    _, _, after_qa = _http(f"{server_url}/api/metrics")
    assert after_qa["external_requests"] == 0
    assert after_qa["challenges_402"] == 0
    assert after_qa["settled_200"] == 0

    # Now send genuine external traffic (1 unpaid 402 + 1 paid 200)
    st_ext_402, _, _ = _http(f"{server_url}/api/v2/report?report_id=ext1", headers={"X-Pilot-QA": "0"})
    assert st_ext_402 == 402
    ext_auth = _make_auth(value="500000", payer=PAYER_B)
    ext_payload = _make_payment_payload(ext_auth, version=2)
    st_ext_200, _, _ = _http(
        f"{server_url}/api/v2/audit",
        method="POST",
        headers={"PAYMENT-SIGNATURE": _encode_b64(ext_payload)},
        body={"target_url": "https://example.com/mcp"},
    )
    assert st_ext_200 == 200

    _, _, after_ext = _http(f"{server_url}/api/metrics")
    assert after_ext["external_requests"] == 2
    assert after_ext["challenges_402"] == 1
    assert after_ext["settled_200"] == 1
    assert after_ext["routes"].get("/api/v2/report") == 1
    assert after_ext["routes"].get("/api/v2/audit") == 1

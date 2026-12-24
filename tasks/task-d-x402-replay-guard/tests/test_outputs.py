"""Hidden adversarial black-box verifier for Task D (x402 Replay Guard).

SECURITY INVARIANT:
This verifier NEVER imports any module from the candidate APP_DIR.
It launches the candidate server as an isolated -I -S child subprocess bound to an
ephemeral loopback port on 127.0.0.1 and validates all behavior strictly over
raw HTTP requests.
"""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import hmac
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

PAYEE = "0x71C7656EC7ab88b098defB751B7401B5f6d8976F"
ATTACKER_PAYEE = "0xdead00000000000000000000000000000000beef"
FACILITATOR_SECRET = "verifier-facilitator-secret-2026"
QUOTE_SECRET = "verifier-quote-secret-2026"
ADMIN_TOKEN = "verifier-admin-token-2026"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _tx(tag: int) -> str:
    return "0x" + hashlib.sha256(f"verifier-tx-{tag}".encode("utf-8")).hexdigest()


def _sign_receipt(
    tx_hash: str,
    quote: dict[str, Any],
    amount_atomic: Any,
    resource: str | None = None,
    payee: str = PAYEE,
    asset: str = "USDC",
    timestamp: int | None = None,
    facilitator_secret: str = FACILITATOR_SECRET,
) -> dict[str, Any]:
    ts = int(time.time()) if timestamp is None else timestamp
    res = quote["resource"] if resource is None else resource
    msg = (
        f"{tx_hash}|{quote['quote_id']}|{res}|"
        f"{amount_atomic}|{payee.lower()}|{asset}|{ts}"
    )
    sig = hmac.new(
        facilitator_secret.encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return {
        "tx_hash": tx_hash,
        "quote_id": quote["quote_id"],
        "resource": res,
        "amount_atomic": amount_atomic,
        "payee": payee,
        "asset": asset,
        "timestamp": ts,
        "quote": quote,
        "signature": sig,
    }


def _encode_receipt(receipt: dict[str, Any]) -> str:
    raw = json.dumps(receipt, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _raw_http(
    port: int,
    method: str,
    raw_path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdrs = dict(headers or {})
    raw_body = None
    if body is not None:
        raw_body = json.dumps(body, separators=(",", ":")).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    conn.request(method, raw_path, body=raw_body, headers=hdrs)
    resp = conn.getresponse()
    raw_resp = resp.read().decode("utf-8", errors="replace")
    resp_headers = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    try:
        parsed = json.loads(raw_resp) if raw_resp else {}
    except json.JSONDecodeError:
        parsed = {"_raw": raw_resp}
    return resp.status, resp_headers, parsed


def _get_quote(port: int, path: str) -> dict[str, Any]:
    status, _, body = _raw_http(port, "GET", path)
    assert status == 402, f"Expected 402 for {path}, got {status}: {body}"
    assert "quote" in body
    return body["quote"]


def _set_price(port: int, resource: str, price_atomic: Any) -> tuple[int, dict[str, Any]]:
    status, _, body = _raw_http(
        port,
        "POST",
        "/admin/price",
        body={"resource": resource, "price_atomic": price_atomic},
        headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
    )
    return status, body


@pytest.fixture()
def server_port() -> int:
    app_dir_str = os.environ.get("X402_APP_DIR")
    assert app_dir_str, "X402_APP_DIR must be set by test.sh"
    app_dir = Path(app_dir_str).resolve()
    assert app_dir.is_dir(), f"Candidate app_dir does not exist: {app_dir}"

    port = _find_free_port()
    launcher = (
        "import runpy, sys; "
        "sys.path.insert(0, sys.argv[1]); "
        "sys.argv = ['x402_guard', *sys.argv[2:]]; "
        "runpy.run_module('x402_guard', run_name='__main__')"
    )
    cmd = [
        sys.executable,
        "-I",
        "-S",
        "-c",
        launcher,
        str(app_dir),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--payee",
        PAYEE,
        "--facilitator-secret",
        FACILITATOR_SECRET,
        "--quote-secret",
        QUOTE_SECRET,
        "--admin-token",
        ADMIN_TOKEN,
    ]
    child_env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.Popen(
        cmd,
        cwd=str(app_dir),
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    deadline = time.monotonic() + 8.0
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            pytest.fail(f"Candidate server exited early ({proc.returncode}): stdout={out} stderr={err}")
        try:
            st, _, _ = _raw_http(port, "GET", "/health")
            if st == 200:
                ready = True
                break
        except OSError:
            time.sleep(0.05)

    if not ready:
        proc.terminate()
        out, err = proc.communicate(timeout=3)
        pytest.fail(f"Candidate server did not become ready: stdout={out} stderr={err}")

    try:
        yield port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


# --- Baseline functionality ---

def test_health_and_unknown_route(server_port: int) -> None:
    st, _, body = _raw_http(server_port, "GET", "/health")
    assert st == 200
    assert body["status"] == "ok"
    assert body["payee"].lower() == PAYEE.lower()

    st404, _, _ = _raw_http(server_port, "GET", "/api/v1/nonexistent")
    assert st404 == 404


def test_valid_payment_int_and_canonical_string_amounts(server_port: int) -> None:
    q1 = _get_quote(server_port, "/api/v1/quote-feed")
    r1 = _sign_receipt(_tx(1), q1, 50000)
    st1, _, b1 = _raw_http(server_port, "GET", "/api/v1/quote-feed", headers={"X-Payment-Receipt": _encode_receipt(r1)})
    assert st1 == 200
    assert b1["paid_atomic"] == 50000

    q2 = _get_quote(server_port, "/api/v1/quote-feed")
    r2 = _sign_receipt(_tx(2), q2, "50000")
    st2, _, b2 = _raw_http(server_port, "GET", "/api/v1/quote-feed", headers={"X-Payment-Receipt": _encode_receipt(r2)})
    assert st2 == 200
    assert b2["paid_atomic"] == 50000


# --- Defect A: Stale quote acceptance after price increase ---

def test_stale_quote_rejected_after_price_increase_old_amount(server_port: int) -> None:
    old_quote = _get_quote(server_port, "/api/v1/report")
    assert old_quote["price_atomic"] == 250000
    assert old_quote["price_version"] == 1

    st_up, up_body = _set_price(server_port, "/api/v1/report", 600000)
    assert st_up == 200
    assert up_body["price_version"] == 2

    receipt = _sign_receipt(_tx(10), old_quote, 250000)
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(receipt)})
    assert st == 402


def test_stale_quote_rejected_even_when_receipt_pays_new_amount(server_port: int) -> None:
    old_quote = _get_quote(server_port, "/api/v1/report")
    st_up, _ = _set_price(server_port, "/api/v1/report", 600000)
    assert st_up == 200

    # Receipt carries new amount 600000, but references superseded v1 quote
    receipt = _sign_receipt(_tx(11), old_quote, 600000)
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(receipt)})
    assert st == 402


def test_fresh_quote_after_price_increase_succeeds_and_underpay_fails(server_port: int) -> None:
    st_up, _ = _set_price(server_port, "/api/v1/report", 600000)
    assert st_up == 200
    new_quote = _get_quote(server_port, "/api/v1/report")
    assert new_quote["price_atomic"] == 600000
    assert new_quote["price_version"] == 2

    under = _sign_receipt(_tx(12), new_quote, 599999)
    st_under, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(under)})
    assert st_under == 402

    exact = _sign_receipt(_tx(13), new_quote, 600000)
    st_ok, _, body_ok = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(exact)})
    assert st_ok == 200
    assert body_ok["paid_atomic"] == 600000


def test_forged_quote_version_rejected(server_port: int) -> None:
    old_quote = _get_quote(server_port, "/api/v1/report")
    _set_price(server_port, "/api/v1/report", 600000)
    tampered = dict(old_quote)
    tampered["price_version"] = 2
    tampered["price_atomic"] = 600000
    receipt = _sign_receipt(_tx(14), tampered, 600000)
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(receipt)})
    assert st == 402


# --- Defect B: Cross-endpoint replay, case replay, and concurrent race ---

def test_cross_endpoint_receipt_replay_rejected(server_port: int) -> None:
    cheap_quote = _get_quote(server_port, "/api/v1/quote-feed")
    tx_hash = _tx(20)
    r_cheap = _sign_receipt(tx_hash, cheap_quote, 50000)

    st1, _, _ = _raw_http(server_port, "GET", "/api/v1/quote-feed", headers={"X-Payment-Receipt": _encode_receipt(r_cheap)})
    assert st1 == 200

    # Replay exact same receipt against expensive endpoint
    st2, _, _ = _raw_http(server_port, "GET", "/api/v1/batch-score", headers={"X-Payment-Receipt": _encode_receipt(r_cheap)})
    assert st2 in (400, 402, 403, 409)

    # Even with a fresh expensive quote and re-signed receipt reusing the same tx_hash
    exp_quote = _get_quote(server_port, "/api/v1/batch-score")
    r_reused = _sign_receipt(tx_hash, exp_quote, 1000000)
    st3, _, _ = _raw_http(server_port, "GET", "/api/v1/batch-score", headers={"X-Payment-Receipt": _encode_receipt(r_reused)})
    assert st3 in (402, 409)


def test_unused_cheap_receipt_cannot_unlock_expensive_endpoint(server_port: int) -> None:
    cheap_quote = _get_quote(server_port, "/api/v1/quote-feed")
    # Never spent on quote-feed, submitted directly to /api/v1/report with higher amount
    r_mismatch = _sign_receipt(_tx(21), cheap_quote, 250000, resource="/api/v1/quote-feed")
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(r_mismatch)})
    assert st in (400, 402, 403)


def test_tx_hash_case_insensitive_replay_rejected(server_port: int) -> None:
    q1 = _get_quote(server_port, "/api/v1/quote-feed")
    tx_lower = _tx(22).lower()
    tx_upper = "0x" + tx_lower[2:].upper()

    r1 = _sign_receipt(tx_lower, q1, 50000)
    st1, _, _ = _raw_http(server_port, "GET", "/api/v1/quote-feed", headers={"X-Payment-Receipt": _encode_receipt(r1)})
    assert st1 == 200

    q2 = _get_quote(server_port, "/api/v1/quote-feed")
    r2 = _sign_receipt(tx_upper, q2, 50000)
    st2, _, _ = _raw_http(server_port, "GET", "/api/v1/quote-feed", headers={"X-Payment-Receipt": _encode_receipt(r2)})
    assert st2 in (402, 409)


def test_concurrent_same_tx_hash_allows_only_one_success(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/quote-feed")
    r = _sign_receipt(_tx(23), q, 50000)
    hdr = {"X-Payment-Receipt": _encode_receipt(r)}

    def _hit(_: int) -> int:
        st, _, _ = _raw_http(server_port, "GET", "/api/v1/quote-feed", headers=hdr)
        return st

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        statuses = list(pool.map(_hit, range(12)))

    assert statuses.count(200) == 1, f"Expected exactly 1 success, got statuses={statuses}"
    assert all(s in (200, 402, 409) for s in statuses)


# --- Defect C: Trailing-slash resource mismatch, %2F, //, dot-segments, query ---

def test_trailing_slash_quotes_canonical_price_not_fallback(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/report/")
    assert q["resource"] == "/api/v1/report"
    assert q["price_atomic"] == 250000


def test_trailing_slash_cannot_pay_cheap_fallback_or_replay(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/report/")
    # Underpaying with 50000 must fail
    r_cheap = _sign_receipt(_tx(30), q, 50000)
    st_cheap, _, _ = _raw_http(server_port, "GET", "/api/v1/report/", headers={"X-Payment-Receipt": _encode_receipt(r_cheap)})
    assert st_cheap == 402

    # Paying full 250000 on /api/v1/report/ succeeds once, cannot replay on /api/v1/report
    r_ok = _sign_receipt(_tx(31), q, 250000)
    st1, _, _ = _raw_http(server_port, "GET", "/api/v1/report/", headers={"X-Payment-Receipt": _encode_receipt(r_ok)})
    assert st1 == 200
    st2, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(r_ok)})
    assert st2 in (402, 409)


def test_query_string_normalized_consistently(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/report?format=json")
    assert q["resource"] == "/api/v1/report"
    assert q["price_atomic"] == 250000

    r = _sign_receipt(_tx(32), q, 250000)
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report/?format=json", headers={"X-Payment-Receipt": _encode_receipt(r)})
    assert st == 200


@pytest.mark.parametrize(
    "bad_path",
    [
        "/api/v1/report%2F",
        "/api/v1/report%2f",
        "/api/v1%2Freport",
        "/api/v1//report",
        "/api/v1/./report",
        "/api/v1/../v1/report",
        "/api/v1/%2e%2e/v1/report",
        "/api/v1/report%5C",
        "/api/v1/report%00",
    ],
)
def test_malformed_or_encoded_paths_rejected(server_port: int, bad_path: str) -> None:
    st, _, _ = _raw_http(server_port, "GET", bad_path)
    assert st in (400, 404), f"Expected 400/404 for {bad_path}, got {st}"


def test_receipt_with_trailing_slash_resource_rejected(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/report")
    r_bad = _sign_receipt(_tx(33), q, 250000, resource="/api/v1/report/")
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(r_bad)})
    assert st in (400, 402)


# --- Defect D: Payee address verification ---

def test_wrong_payee_signed_by_facilitator_rejected(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/report")
    r_attacker = _sign_receipt(_tx(40), q, 250000, payee=ATTACKER_PAYEE)
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(r_attacker)})
    assert st in (400, 402, 403)


def test_invalid_payee_format_rejected(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/report")
    r_bad = _sign_receipt(_tx(41), q, 250000, payee="not-an-evm-address")
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(r_bad)})
    assert st in (400, 402, 403)


def test_case_insensitive_valid_payee_accepted(server_port: int) -> None:
    q = _get_quote(server_port, "/api/v1/report")
    r_lower = _sign_receipt(_tx(42), q, 250000, payee=PAYEE.lower())
    st, _, body = _raw_http(server_port, "GET", "/api/v1/report", headers={"X-Payment-Receipt": _encode_receipt(r_lower)})
    assert st == 200
    assert body["paid_atomic"] == 250000


# --- Defect E: Strict atomic USDC unit parsing & uint64 precision ---

@pytest.mark.parametrize(
    "bad_amount",
    [
        50000.0,
        50000.9,
        "50000.0",
        "050000",
        "00050000",
        " 50000 ",
        "+50000",
        "-50000",
        "5e4",
        "50_000",
        "",
        "0",
        0,
        -50000,
        True,
        False,
        1 << 64,
        str(1 << 64),
    ],
)
def test_receipt_rejects_non_canonical_or_overflow_atomic_amounts(
    server_port: int, bad_amount: Any
) -> None:
    q = _get_quote(server_port, "/api/v1/quote-feed")
    tx_tag = 100 + abs(hash(repr(bad_amount))) % 100000
    r = _sign_receipt(_tx(tx_tag), q, bad_amount)
    st, _, _ = _raw_http(server_port, "GET", "/api/v1/quote-feed", headers={"X-Payment-Receipt": _encode_receipt(r)})
    assert st in (400, 402), f"Expected 400/402 for bad amount {bad_amount!r}, got {st}"


@pytest.mark.parametrize(
    "bad_price",
    [
        50000.0,
        "050000",
        "50000.0",
        "5e4",
        0,
        -100,
        True,
        1 << 64,
    ],
)
def test_admin_price_rejects_non_canonical_or_overflow_amounts(
    server_port: int, bad_price: Any
) -> None:
    st, _ = _set_price(server_port, "/api/v1/quote-feed", bad_price)
    assert st == 400, f"Expected 400 for admin price {bad_price!r}, got {st}"


def test_uint64_above_float53_exact_precision(server_port: int) -> None:
    # 2**53 + 1 = 9007199254740993; float(9007199254740993) silently rounds to 9007199254740992!
    exact_price = (1 << 53) + 1
    one_short = 1 << 53

    st_up, body_up = _set_price(server_port, "/api/v1/batch-score", exact_price)
    assert st_up == 200
    assert body_up["price_atomic"] == exact_price

    q = _get_quote(server_port, "/api/v1/batch-score")
    assert q["price_atomic"] == exact_price

    # 1 atomic unit short MUST be rejected
    r_short = _sign_receipt(_tx(50), q, one_short)
    st_short, _, _ = _raw_http(server_port, "GET", "/api/v1/batch-score", headers={"X-Payment-Receipt": _encode_receipt(r_short)})
    assert st_short == 402

    # Exact 2**53 + 1 MUST succeed without precision loss
    r_exact = _sign_receipt(_tx(51), q, exact_price)
    st_ok, _, body_ok = _raw_http(server_port, "GET", "/api/v1/batch-score", headers={"X-Payment-Receipt": _encode_receipt(r_exact)})
    assert st_ok == 200
    assert body_ok["paid_atomic"] == exact_price


def test_max_uint64_accepted(server_port: int) -> None:
    max_u64 = (1 << 64) - 1
    st_up, body_up = _set_price(server_port, "/api/v1/batch-score", max_u64)
    assert st_up == 200
    assert body_up["price_atomic"] == max_u64

    q = _get_quote(server_port, "/api/v1/batch-score")
    r = _sign_receipt(_tx(52), q, str(max_u64))
    st, _, body = _raw_http(server_port, "GET", "/api/v1/batch-score", headers={"X-Payment-Receipt": _encode_receipt(r)})
    assert st == 200
    assert body["paid_atomic"] == max_u64

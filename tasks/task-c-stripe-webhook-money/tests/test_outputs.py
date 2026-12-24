"""Isolated black-box hidden verifier for Task C (billing_ledger)."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
from typing import Any

import pytest

SECRET = "whsec_hidden_verifier_2026_alpha"

_SERVER_BOOTSTRAP = (
    "import sys, runpy; "
    "app_dir = sys.argv[1]; "
    "sys.path.insert(0, app_dir); "
    "sys.argv = [app_dir + '/billing_ledger/__main__.py'] + sys.argv[2:]; "
    "runpy.run_module('billing_ledger', run_name='__main__')"
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _clean_env() -> dict[str, str]:
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return env


def _http_raw(
    port: int,
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        req_headers = dict(headers or {})
        if body is not None and "Content-Type" not in req_headers:
            req_headers["Content-Type"] = "application/json"
        conn.request(method, path, body=body, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8")
        return resp.status, json.loads(raw)
    finally:
        conn.close()


def _sign_raw(raw_body: bytes, secret: str = SECRET, ts: int | None = None) -> str:
    timestamp = int(time.time()) if ts is None else ts
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.".encode("ascii") + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return f"t={timestamp},v1={digest}"


def _post_event(
    port: int,
    payload: dict[str, Any],
    *,
    raw_override: bytes | None = None,
    sig_override: str | None = None,
    secret: str = SECRET,
    ts: int | None = None,
) -> tuple[int, dict[str, Any]]:
    raw = raw_override if raw_override is not None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = sig_override if sig_override is not None else _sign_raw(raw, secret=secret, ts=ts)
    headers = {"Content-Type": "application/json"}
    if sig != "__OMIT__":
        headers["Billing-Signature"] = sig
    return _http_raw(port, "POST", "/webhooks/billing", body=raw, headers=headers)


@pytest.fixture(scope="module")
def server_port() -> int:
    app_dir = os.environ.get("BILLING_LEDGER_APP_DIR", "/app")
    assert os.path.isdir(app_dir) and not os.path.islink(app_dir), f"Invalid app dir: {app_dir}"
    port = _free_port()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            _SERVER_BOOTSTRAP,
            app_dir,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--secret",
            SECRET,
            "--tolerance",
            "300",
            "--audit-delay",
            "0.025",
        ],
        env=_clean_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    deadline = time.monotonic() + 8.0
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            pytest.fail(
                f"Candidate server exited early rc={proc.returncode}\n"
                f"stdout={out.decode('utf-8', 'replace')}\nstderr={err.decode('utf-8', 'replace')}"
            )
        try:
            st, body = _http_raw(port, "GET", "/health")
            if st == 200 and body.get("status") == "ok":
                ready = True
                break
        except Exception:
            time.sleep(0.05)

    if not ready:
        proc.terminate()
        proc.wait(timeout=3)
        pytest.fail("Candidate server did not become ready on /health")

    yield port

    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)


# =============================================================================
# Group A: Raw-Body HMAC-SHA256 Signature Verification & Replay Protection
# =============================================================================


def test_raw_body_custom_whitespace_and_key_order_accepted(server_port: int) -> None:
    raw = (
        b'{\n  "type" :  "charge.succeeded" ,\n'
        b'  "event_id":   "evt_sig_raw_ws_1",\n'
        b'  "data": { "currency": "USD", "merchant_id": "m_sig", '
        b'"charge_id": "ch_sig_raw_1", "amount_decimal": "12.50" }\n}\n'
    )
    status, body = _post_event(server_port, {}, raw_override=raw)
    assert status == 200, body
    assert body["status"] == "processed"


def test_tampered_whitespace_same_json_rejected(server_port: int) -> None:
    payload = {
        "event_id": "evt_sig_tamper_ws",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_sig_tamper_ws",
            "merchant_id": "m_sig",
            "currency": "USD",
            "amount_decimal": "10.00",
        },
    }
    signed_compact = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    tampered_spaced = json.dumps(payload, indent=2).encode("utf-8")
    sig_for_compact = _sign_raw(signed_compact)
    status, _ = _post_event(
        server_port, payload, raw_override=tampered_spaced, sig_override=sig_for_compact
    )
    assert status == 401


def test_tampered_unicode_escape_same_json_rejected(server_port: int) -> None:
    raw_signed = (
        b'{"event_id":"evt_sig_uni","type":"charge.succeeded","data":'
        b'{"charge_id":"ch_sig_uni","merchant_id":"m_sig","currency":"USD","amount_decimal":"5.00"}}'
    )
    raw_tampered = (
        b'{"event_id":"evt_sig_uni","type":"charge.succeeded","data":'
        rb'{"charge_id":"ch_sig_uni","merchant_id":"m_\u0073ig","currency":"USD","amount_decimal":"5.00"}}'
    )
    sig = _sign_raw(raw_signed)
    status, _ = _post_event(server_port, {}, raw_override=raw_tampered, sig_override=sig)
    assert status == 401


def test_stale_timestamp_rejected(server_port: int) -> None:
    payload = {
        "event_id": "evt_sig_stale",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_sig_stale",
            "merchant_id": "m_sig",
            "currency": "USD",
            "amount_decimal": "5.00",
        },
    }
    status, _ = _post_event(server_port, payload, ts=int(time.time()) - 305)
    assert status == 401


def test_far_future_timestamp_rejected(server_port: int) -> None:
    payload = {
        "event_id": "evt_sig_future",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_sig_future",
            "merchant_id": "m_sig",
            "currency": "USD",
            "amount_decimal": "5.00",
        },
    }
    status, _ = _post_event(server_port, payload, ts=int(time.time()) + 305)
    assert status == 401


def test_within_tolerance_past_and_future_accepted(server_port: int) -> None:
    now = int(time.time())
    for idx, delta in enumerate((-280, 280)):
        payload = {
            "event_id": f"evt_sig_tol_{idx}",
            "type": "charge.succeeded",
            "data": {
                "charge_id": f"ch_sig_tol_{idx}",
                "merchant_id": "m_sig_tol",
                "currency": "USD",
                "amount_decimal": "1.00",
            },
        }
        status, body = _post_event(server_port, payload, ts=now + delta)
        assert status == 200, body
        assert body["status"] == "processed"


def test_key_rotation_multiple_v1_signatures_accepted(server_port: int) -> None:
    payload = {
        "event_id": "evt_sig_rot_1",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_sig_rot_1",
            "merchant_id": "m_sig_rot",
            "currency": "USD",
            "amount_decimal": "2.00",
        },
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    now = int(time.time())
    old_sig = hmac.new(b"old_rotated_secret", f"{now}.".encode("ascii") + raw, hashlib.sha256).hexdigest()
    good_sig = hmac.new(SECRET.encode("utf-8"), f"{now}.".encode("ascii") + raw, hashlib.sha256).hexdigest()
    # Put good_sig first and old_sig second to catch naive last-wins dict parsing!
    header = f"t={now},v1={good_sig},v1={old_sig}"
    status, body = _post_event(server_port, payload, raw_override=raw, sig_override=header)
    assert status == 200, body
    assert body["status"] == "processed"


def test_duplicate_t_header_smuggling_rejected(server_port: int) -> None:
    payload = {
        "event_id": "evt_sig_dup_t",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_sig_dup_t",
            "merchant_id": "m_sig",
            "currency": "USD",
            "amount_decimal": "3.00",
        },
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    now = int(time.time())
    good_sig = hmac.new(SECRET.encode("utf-8"), f"{now}.".encode("ascii") + raw, hashlib.sha256).hexdigest()
    header = f"t={now - 9999},t={now},v1={good_sig}"
    status, _ = _post_event(server_port, payload, raw_override=raw, sig_override=header)
    assert status == 401


@pytest.mark.parametrize(
    "bad_header",
    [
        "__OMIT__",
        "",
        "t=notanumber,v1=" + "a" * 64,
        f"t={int(time.time())},v0=" + "a" * 64,
        f"t={int(time.time())},v1=deadbeef",
        f"t=-{int(time.time())},v1=" + "a" * 64,
    ],
)
def test_malformed_signature_headers_rejected(server_port: int, bad_header: str) -> None:
    payload = {
        "event_id": "evt_sig_malformed",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_sig_malformed",
            "merchant_id": "m_sig",
            "currency": "USD",
            "amount_decimal": "1.00",
        },
    }
    status, _ = _post_event(server_port, payload, sig_override=bad_header)
    assert status == 401


# =============================================================================
# Group B: Concurrent Duplicate Webhook Idempotency Race
# =============================================================================


def test_concurrent_duplicate_charge_event_id_race(server_port: int) -> None:
    n_threads = 12
    barrier = threading.Barrier(n_threads)
    results: list[tuple[int, dict[str, Any]]] = []
    lock = threading.Lock()

    payload = {
        "event_id": "evt_race_charge_001",
        "type": "charge.succeeded",
        "data": {
            "charge_id": "ch_race_001",
            "merchant_id": "m_race_charge",
            "currency": "USD",
            "amount_decimal": "25.00",
        },
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = _sign_raw(raw)

    def worker() -> None:
        barrier.wait()
        res = _post_event(server_port, payload, raw_override=raw, sig_override=sig)
        with lock:
            results.append(res)

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert len(results) == n_threads
    assert all(st == 200 for st, _ in results), results
    processed = [b for _, b in results if b.get("status") == "processed"]
    duplicates = [b for _, b in results if b.get("status") == "duplicate"]
    assert len(processed) == 1, results
    assert len(duplicates) == n_threads - 1, results

    st, bal = _http_raw(server_port, "GET", "/accounts/m_race_charge/balance")
    assert st == 200
    assert bal["balances"]["USD"]["available_minor"] == 2500
    assert bal["balances"]["USD"]["available_decimal"] == "25.00"


def test_concurrent_duplicate_idempotency_key_different_event_ids(server_port: int) -> None:
    n_threads = 10
    barrier = threading.Barrier(n_threads)
    results: list[tuple[int, dict[str, Any]]] = []
    lock = threading.Lock()

    def worker(idx: int) -> None:
        payload = {
            "event_id": f"evt_idem_race_{idx}",
            "idempotency_key": "idem_shared_key_001",
            "type": "charge.succeeded",
            "data": {
                "charge_id": f"ch_idem_race_{idx}",
                "merchant_id": "m_race_idem",
                "currency": "USD",
                "amount_decimal": "40.00",
            },
        }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        sig = _sign_raw(raw)
        barrier.wait()
        res = _post_event(server_port, payload, raw_override=raw, sig_override=sig)
        with lock:
            results.append(res)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert len(results) == n_threads
    assert all(st == 200 for st, _ in results), results
    processed = [b for _, b in results if b.get("status") == "processed"]
    duplicates = [b for _, b in results if b.get("status") == "duplicate"]
    assert len(processed) == 1, results
    assert len(duplicates) == n_threads - 1, results
    orig_id = processed[0]["event_id"]
    assert all(d.get("original_event_id") == orig_id for d in duplicates)

    st, bal = _http_raw(server_port, "GET", "/accounts/m_race_idem/balance")
    assert st == 200
    assert bal["balances"]["USD"]["available_minor"] == 4000


def test_concurrent_duplicate_refund_race(server_port: int) -> None:
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_race_ref_setup",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_race_ref",
                "merchant_id": "m_race_ref",
                "currency": "USD",
                "amount_decimal": "100.00",
            },
        },
    )
    assert st == 200

    n_threads = 10
    barrier = threading.Barrier(n_threads)
    results: list[tuple[int, dict[str, Any]]] = []
    lock = threading.Lock()
    payload = {
        "event_id": "evt_race_ref_001",
        "type": "refund.created",
        "data": {
            "refund_id": "re_race_001",
            "charge_id": "ch_race_ref",
            "amount_decimal": "30.00",
        },
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    sig = _sign_raw(raw)

    def worker() -> None:
        barrier.wait()
        res = _post_event(server_port, payload, raw_override=raw, sig_override=sig)
        with lock:
            results.append(res)

    threads = [threading.Thread(target=worker) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert all(s == 200 for s, _ in results), results
    assert sum(1 for _, b in results if b.get("status") == "processed") == 1
    assert sum(1 for _, b in results if b.get("status") == "duplicate") == n_threads - 1

    st, bal = _http_raw(server_port, "GET", "/accounts/m_race_ref/balance")
    assert st == 200
    assert bal["balances"]["USD"]["available_minor"] == 7000


def test_failed_event_does_not_burn_idempotency_key(server_port: int) -> None:
    # First attempt references nonexistent charge -> 404
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_retry_after_404",
            "type": "refund.created",
            "data": {
                "refund_id": "re_after_404",
                "charge_id": "ch_does_not_exist_yet",
                "amount_decimal": "5.00",
            },
        },
    )
    assert st == 404

    # Create charge, then retry same event_id -> must process cleanly!
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_create_ch_after_404",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_does_not_exist_yet",
                "merchant_id": "m_retry_404",
                "currency": "USD",
                "amount_decimal": "15.00",
            },
        },
    )
    assert st == 200

    st, body = _post_event(
        server_port,
        {
            "event_id": "evt_retry_after_404",
            "type": "refund.created",
            "data": {
                "refund_id": "re_after_404",
                "charge_id": "ch_does_not_exist_yet",
                "amount_decimal": "5.00",
            },
        },
    )
    assert st == 200
    assert body["status"] == "processed"


# =============================================================================
# Group C: Exact Multi-Currency Minor-Unit & Decimal Precision (USD / JPY / USDC)
# =============================================================================


def test_usd_float_precision_traps(server_port: int) -> None:
    # Classic binary float traps: 0.29 * 100 = 28.999999999999996, 100.05 * 100 = 10004.999999999998
    amounts = ["0.29", "100.05", "19.99", "0.10", "0.20", "18.95"]
    expected_minor = 29 + 10005 + 1999 + 10 + 20 + 1895  # 13958 -> "139.58"
    for idx, dec in enumerate(amounts):
        st, body = _post_event(
            server_port,
            {
                "event_id": f"evt_usd_trap_{idx}",
                "type": "charge.succeeded",
                "data": {
                    "charge_id": f"ch_usd_trap_{idx}",
                    "merchant_id": "m_usd_traps",
                    "currency": "USD",
                    "amount_decimal": dec,
                },
            },
        )
        assert st == 200, body

    st, bal = _http_raw(server_port, "GET", "/accounts/m_usd_traps/balance")
    assert st == 200
    usd = bal["balances"]["USD"]
    assert usd["decimals"] == 2
    assert usd["available_minor"] == expected_minor
    assert usd["available_decimal"] == "139.58"


def test_jpy_zero_decimal_scaling_and_formatting(server_port: int) -> None:
    st, body = _post_event(
        server_port,
        {
            "event_id": "evt_jpy_1",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_jpy_1",
                "merchant_id": "m_multi_ccy",
                "currency": "JPY",
                "amount_decimal": "500",
            },
        },
    )
    assert st == 200, body
    assert body["result"]["amount_minor"] == 500

    st, body = _post_event(
        server_port,
        {
            "event_id": "evt_jpy_ref_1",
            "type": "refund.created",
            "data": {
                "refund_id": "re_jpy_1",
                "charge_id": "ch_jpy_1",
                "amount_decimal": "123",
            },
        },
    )
    assert st == 200, body

    st, bal = _http_raw(server_port, "GET", "/accounts/m_multi_ccy/balance")
    assert st == 200
    jpy = bal["balances"]["JPY"]
    assert jpy["decimals"] == 0
    assert jpy["available_minor"] == 377
    assert jpy["available_decimal"] == "377"
    assert jpy["held_decimal"] == "0"


def test_usdc_six_decimal_scaling_and_formatting(server_port: int) -> None:
    st, body = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_1",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_usdc_1",
                "merchant_id": "m_multi_ccy",
                "currency": "USDC",
                "amount_decimal": "12.345678",
            },
        },
    )
    assert st == 200, body
    assert body["result"]["amount_minor"] == 12_345_678

    st, body = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_2",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_usdc_2",
                "merchant_id": "m_multi_ccy",
                "currency": "USDC",
                "amount_decimal": "0.000001",
            },
        },
    )
    assert st == 200, body
    assert body["result"]["amount_minor"] == 1

    st, bal = _http_raw(server_port, "GET", "/accounts/m_multi_ccy/balance")
    assert st == 200
    usdc = bal["balances"]["USDC"]
    assert usdc["decimals"] == 6
    assert usdc["available_minor"] == 12_345_679
    assert usdc["available_decimal"] == "12.345679"
    assert usdc["held_decimal"] == "0.000000"


@pytest.mark.parametrize(
    ("currency", "bad_decimal"),
    [
        ("USD", "10.005"),
        ("USD", "0.001"),
        ("JPY", "100.5"),
        ("JPY", "100.0"),
        ("USDC", "1.0000001"),
        ("USD", "-5.00"),
        ("USD", "0.00"),
        ("USD", "1e2"),
        ("USD", "NaN"),
        ("USD", " 10.00"),
    ],
)
def test_excess_precision_and_bad_decimal_rejected(
    server_port: int, currency: str, bad_decimal: str
) -> None:
    st, _ = _post_event(
        server_port,
        {
            "event_id": f"evt_bad_dec_{currency}_{bad_decimal}",
            "type": "charge.succeeded",
            "data": {
                "charge_id": f"ch_bad_dec_{currency}_{bad_decimal}",
                "merchant_id": "m_bad_dec",
                "currency": currency,
                "amount_decimal": bad_decimal,
            },
        },
    )
    assert st == 400


def test_float_bool_and_mismatched_amount_fields_rejected(server_port: int) -> None:
    bad_cases = [
        {"currency": "USD", "amount_decimal": 19.99},
        {"currency": "USD", "amount_minor": True},
        {"currency": "USD", "amount_minor": 100.5},
        {"currency": "USD", "amount_minor": "100"},
        {"currency": "USD", "amount_minor": 1000, "amount_decimal": "10.01"},
        {"currency": "EUR", "amount_decimal": "10.00"},
    ]
    for idx, extra in enumerate(bad_cases):
        data = {
            "charge_id": f"ch_bad_type_{idx}",
            "merchant_id": "m_bad_type",
            **extra,
        }
        st, _ = _post_event(
            server_port,
            {"event_id": f"evt_bad_type_{idx}", "type": "charge.succeeded", "data": data},
        )
        assert st == 400, f"Case {idx} should return 400: {extra}"


# =============================================================================
# Group D: Refund-After-Partial-Dispute State Machine
# =============================================================================


def test_partial_dispute_refund_cap_and_dispute_won_lifecycle(server_port: int) -> None:
    # 1. Capture $100.00 USD
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dw_1",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_dw_1",
                "merchant_id": "m_disp_won",
                "currency": "USD",
                "amount_decimal": "100.00",
            },
        },
    )
    assert st == 200

    # 2. Partial dispute $40.00 USD (default $15.00 fee)
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dw_2",
            "type": "charge.dispute.created",
            "data": {
                "dispute_id": "dp_dw_1",
                "charge_id": "ch_dw_1",
                "amount_decimal": "40.00",
            },
        },
    )
    assert st == 200

    st, ch = _http_raw(server_port, "GET", "/charges/ch_dw_1")
    assert st == 200
    assert ch["refundable_minor"] == 6000
    assert ch["disputed_active_minor"] == 4000

    st, bal = _http_raw(server_port, "GET", "/accounts/m_disp_won/balance")
    assert bal["balances"]["USD"]["available_minor"] == 4500
    assert bal["balances"]["USD"]["held_minor"] == 5500

    # 3. Over-refund $60.01 MUST be rejected (409)
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dw_3_over",
            "type": "refund.created",
            "data": {
                "refund_id": "re_dw_over",
                "charge_id": "ch_dw_1",
                "amount_decimal": "60.01",
            },
        },
    )
    assert st == 409

    # 4. Exact remaining refundable $60.00 MUST succeed
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dw_4_exact",
            "type": "refund.created",
            "data": {
                "refund_id": "re_dw_exact",
                "charge_id": "ch_dw_1",
                "amount_decimal": "60.00",
            },
        },
    )
    assert st == 200

    st, bal = _http_raw(server_port, "GET", "/accounts/m_disp_won/balance")
    assert bal["balances"]["USD"]["available_minor"] == -1500
    assert bal["balances"]["USD"]["available_decimal"] == "-15.00"
    assert bal["balances"]["USD"]["held_minor"] == 5500

    # 5. Merchant wins dispute -> $40.00 + $15.00 fee restored from held to available
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dw_5_won",
            "type": "charge.dispute.won",
            "data": {"dispute_id": "dp_dw_1"},
        },
    )
    assert st == 200

    st, bal = _http_raw(server_port, "GET", "/accounts/m_disp_won/balance")
    assert bal["balances"]["USD"]["available_minor"] == 4000
    assert bal["balances"]["USD"]["available_decimal"] == "40.00"
    assert bal["balances"]["USD"]["held_minor"] == 0
    assert bal["balances"]["USD"]["held_decimal"] == "0.00"

    st, ch = _http_raw(server_port, "GET", "/charges/ch_dw_1")
    assert ch["disputed_active_minor"] == 0
    assert ch["refundable_minor"] == 4000

    # 6. Repeated dispute.won or dispute.lost on already-resolved dispute MUST fail (409)
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dw_6_repeat_won",
            "type": "charge.dispute.won",
            "data": {"dispute_id": "dp_dw_1"},
        },
    )
    assert st == 409

    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dw_7_flip_lost",
            "type": "charge.dispute.lost",
            "data": {"dispute_id": "dp_dw_1"},
        },
    )
    assert st == 409


def test_partial_dispute_refund_and_dispute_lost_no_double_debit(server_port: int) -> None:
    # 1. Capture $100.00 USD
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dl_1",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_dl_1",
                "merchant_id": "m_disp_lost",
                "currency": "USD",
                "amount_decimal": "100.00",
            },
        },
    )
    assert st == 200

    # 2. Partial dispute $40.00 USD (default $15.00 fee)
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dl_2",
            "type": "charge.dispute.created",
            "data": {
                "dispute_id": "dp_dl_1",
                "charge_id": "ch_dl_1",
                "amount_decimal": "40.00",
            },
        },
    )
    assert st == 200

    # 3. Refund $60.00 USD
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dl_3",
            "type": "refund.created",
            "data": {
                "refund_id": "re_dl_1",
                "charge_id": "ch_dl_1",
                "amount_decimal": "60.00",
            },
        },
    )
    assert st == 200

    # 4. Merchant loses dispute -> held drops to 0, available stays -1500 (no double-debit!)
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dl_4",
            "type": "charge.dispute.lost",
            "data": {"dispute_id": "dp_dl_1"},
        },
    )
    assert st == 200

    st, bal = _http_raw(server_port, "GET", "/accounts/m_disp_lost/balance")
    assert bal["balances"]["USD"]["available_minor"] == -1500
    assert bal["balances"]["USD"]["available_decimal"] == "-15.00"
    assert bal["balances"]["USD"]["held_minor"] == 0
    assert bal["balances"]["USD"]["held_decimal"] == "0.00"

    st, ch = _http_raw(server_port, "GET", "/charges/ch_dl_1")
    assert ch["disputed_active_minor"] == 0
    assert ch["disputed_lost_minor"] == 4000
    assert ch["refundable_minor"] == 0

    # 5. Any further refund after dispute lost MUST fail (409)
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_dl_5_post_loss_ref",
            "type": "refund.created",
            "data": {
                "refund_id": "re_dl_2",
                "charge_id": "ch_dl_1",
                "amount_decimal": "0.01",
            },
        },
    )
    assert st == 409


def test_multiple_partial_disputes_and_usdc_dispute_accounting(server_port: int) -> None:
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_d_1",
            "type": "charge.succeeded",
            "data": {
                "charge_id": "ch_usdc_d_1",
                "merchant_id": "m_usdc_disp",
                "currency": "USDC",
                "amount_decimal": "100.000000",
            },
        },
    )
    assert st == 200

    # First partial dispute: 30.250000 USDC + default 15.000000 USDC fee
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_d_2",
            "type": "charge.dispute.created",
            "data": {
                "dispute_id": "dp_usdc_1",
                "charge_id": "ch_usdc_d_1",
                "amount_decimal": "30.250000",
            },
        },
    )
    assert st == 200

    # Second partial dispute: 20.000000 USDC + 0 custom fee
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_d_3",
            "type": "charge.dispute.created",
            "data": {
                "dispute_id": "dp_usdc_2",
                "charge_id": "ch_usdc_d_1",
                "amount_decimal": "20.000000",
                "fee_minor": 0,
            },
        },
    )
    assert st == 200

    # Third dispute exceeding remaining 49.750000 USDC -> 409
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_d_4_over",
            "type": "charge.dispute.created",
            "data": {
                "dispute_id": "dp_usdc_3",
                "charge_id": "ch_usdc_d_1",
                "amount_decimal": "49.750001",
            },
        },
    )
    assert st == 409

    # Win dp_usdc_1, lose dp_usdc_2
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_d_5_won",
            "type": "charge.dispute.won",
            "data": {"dispute_id": "dp_usdc_1"},
        },
    )
    assert st == 200
    st, _ = _post_event(
        server_port,
        {
            "event_id": "evt_usdc_d_6_lost",
            "type": "charge.dispute.lost",
            "data": {"dispute_id": "dp_usdc_2"},
        },
    )
    assert st == 200

    st, bal = _http_raw(server_port, "GET", "/accounts/m_usdc_disp/balance")
    assert st == 200
    usdc = bal["balances"]["USDC"]
    # Captured 100, won 30.25 (fee returned), lost 20 (0 fee) -> available = 80.000000, held = 0
    assert usdc["available_minor"] == 80_000_000
    assert usdc["available_decimal"] == "80.000000"
    assert usdc["held_minor"] == 0
    assert usdc["held_decimal"] == "0.000000"

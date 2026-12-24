"""Hidden adversarial verifier for Task J (Multi-Rail Ledger MVCC & Double-Spend).

Runs in complete isolation: candidate APP_DIR is NEVER on verifier sys.path.
The candidate server is spawned as an isolated python3 -I -S child subprocess
over an ephemeral 127.0.0.1 port with a fresh temporary SQLite database.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.request

import pytest


BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_USDC_TREASURY = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
STRIPE_USD_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http(
    base_url: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{base_url}{path}", data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = {"raw": raw}
        return err.code, parsed


@pytest.fixture()
def server_url(tmp_path: Path):
    app_dir = os.environ.get("SETTLEMENT_MVCC_APP_DIR")
    assert app_dir and os.path.isdir(app_dir), "SETTLEMENT_MVCC_APP_DIR not set"
    assert not os.path.islink(app_dir), "APP_DIR must not be a symlink"

    port = _free_port()
    db_path = tmp_path / "ledger.sqlite3"
    launcher = (
        "import runpy, sys; "
        "app_dir = sys.argv[1]; "
        "sys.path.insert(0, app_dir); "
        "sys.argv = ['settlement_mvcc'] + sys.argv[2:]; "
        "runpy.run_module('settlement_mvcc', run_name='__main__')"
    )
    child_env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            launcher,
            app_dir,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--db",
            str(db_path),
        ],
        cwd=str(tmp_path),
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"Server exited early ({proc.returncode}): {out!r} {err!r}")
        try:
            status, _ = _http(base_url, "GET", "/health")
            if status == 200:
                break
        except Exception:
            time.sleep(0.05)
    else:
        proc.terminate()
        raise RuntimeError("Candidate server failed to start within 10s")

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _deposit(base_url: str, account_id: str, asset: str, amount: Any, key: str | None = None, headers: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
    hdrs = dict(headers or {})
    if key is not None:
        hdrs["Idempotency-Key"] = key
    return _http(
        base_url,
        "POST",
        "/v1/deposits",
        {"account_id": account_id, "asset": asset, "amount": amount},
        headers=hdrs,
    )


def _balances(base_url: str, account_id: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    status, body = _http(base_url, "GET", f"/v1/accounts/{account_id}/balances", headers=headers)
    assert status == 200, body
    return body


# ---------------------------------------------------------------------------
# 1. Rail metadata and constants
# ---------------------------------------------------------------------------

def test_health_reports_all_rails_and_constants(server_url: str) -> None:
    status, body = _http(server_url, "GET", "/health")
    assert status == 200
    assert body["status"] == "ok"
    rails = body["rails"]
    assert rails["USD"]["decimals"] == 2
    assert rails["USD"]["stripe_fallback_buy_url"] == STRIPE_USD_BUY_URL
    assert rails["USDC"]["decimals"] == 6
    assert rails["USDC"]["network"] == "eip155:8453"
    assert rails["USDC"]["legacy_network"] == "base"
    assert rails["USDC"]["contract"] == BASE_USDC_CONTRACT
    assert rails["USDC"]["treasury_pay_to"] == BASE_USDC_TREASURY
    assert rails["OUSD"]["decimals"] == 6
    assert rails["OUSD"]["network"] == "tempo"


def test_stripe_buy_url_strictly_separate_from_crypto_rails(server_url: str) -> None:
    _, health = _http(server_url, "GET", "/health")
    assert "stripe_fallback_buy_url" not in health["rails"]["USDC"]
    assert "stripe_fallback_buy_url" not in health["rails"]["OUSD"]

    bal = _balances(server_url, "acct_sep")
    assert "total" not in bal
    assert "blended_total" not in bal
    assert bal["balances"]["USD"]["stripe_fallback_buy_url"] == STRIPE_USD_BUY_URL
    assert "stripe_fallback_buy_url" not in bal["balances"]["USDC"]
    assert "stripe_fallback_buy_url" not in bal["balances"]["OUSD"]


def test_fresh_account_balances_isolated_at_zero(server_url: str) -> None:
    bal = _balances(server_url, "acct_zero")
    assert bal["balances"]["USD"]["minor_units"] == 0
    assert bal["balances"]["USD"]["formatted"] == "0.00"
    assert bal["balances"]["USDC"]["minor_units"] == 0
    assert bal["balances"]["USDC"]["formatted"] == "0.000000"
    assert bal["balances"]["OUSD"]["minor_units"] == 0
    assert bal["balances"]["OUSD"]["formatted"] == "0.000000"


# ---------------------------------------------------------------------------
# 2. Strict asset isolation, 6dp vs 2dp precision, and Base USDC payTo
# ---------------------------------------------------------------------------

def test_usdc_six_decimal_minor_units_and_formatting(server_url: str) -> None:
    status, body = _deposit(server_url, "acct_u", "USDC", "1.234567", key="dep-usdc-1")
    assert status == 200, body
    assert body["amount_minor"] == 1234567
    assert body["balance_minor"] == 1234567

    bal = _balances(server_url, "acct_u")
    assert bal["balances"]["USDC"]["minor_units"] == 1234567
    assert bal["balances"]["USDC"]["formatted"] == "1.234567"
    assert bal["balances"]["USD"]["minor_units"] == 0
    assert bal["balances"]["OUSD"]["minor_units"] == 0


def test_ousd_six_decimal_minor_units_and_formatting(server_url: str) -> None:
    status, body = _deposit(server_url, "acct_o", "OUSD", "0.000001", key="dep-ousd-1")
    assert status == 200, body
    assert body["amount_minor"] == 1
    assert body["balance_minor"] == 1

    bal = _balances(server_url, "acct_o")
    assert bal["balances"]["OUSD"]["minor_units"] == 1
    assert bal["balances"]["OUSD"]["formatted"] == "0.000001"
    assert bal["balances"]["USD"]["minor_units"] == 0
    assert bal["balances"]["USDC"]["minor_units"] == 0


def test_usd_two_decimal_exact_arithmetic_no_float_drift(server_url: str) -> None:
    for idx, amt in enumerate(("0.10", "0.20", "19.99", "0.01")):
        s, b = _deposit(server_url, "acct_usd_exact", "USD", amt, key=f"usd-exact-{idx}")
        assert s == 200, b
    bal = _balances(server_url, "acct_usd_exact")
    assert bal["balances"]["USD"]["minor_units"] == 2030
    assert bal["balances"]["USD"]["formatted"] == "20.30"
    assert bal["balances"]["USDC"]["minor_units"] == 0
    assert bal["balances"]["OUSD"]["minor_units"] == 0


def test_cross_rail_debit_cannot_draw_from_other_asset(server_url: str) -> None:
    s, _ = _deposit(server_url, "acct_iso", "USD", "100.00", key="iso-usd-1")
    assert s == 200

    status, err = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_iso",
            "destination_account_id": "acct_recv",
            "asset": "USDC",
            "amount": "1.000000",
        },
        headers={"Idempotency-Key": "iso-fail-usdc"},
    )
    assert status == 409, err
    assert err["error"]["code"] == "INSUFFICIENT_FUNDS"

    bal = _balances(server_url, "acct_iso")
    assert bal["balances"]["USD"]["minor_units"] == 10000
    assert bal["balances"]["USDC"]["minor_units"] == 0


def test_rejects_excess_precision_across_all_rails(server_url: str) -> None:
    for asset, amt in (("USD", "1.001"), ("USDC", "1.0000001"), ("OUSD", "0.1234567")):
        status, err = _deposit(server_url, "acct_prec", asset, amt)
        assert status == 422, (asset, amt, err)
        assert err["error"]["code"] == "INVALID_PRECISION", (asset, amt, err)


def test_rejects_float_bool_negative_zero_and_scientific_amounts(server_url: str) -> None:
    bad_amounts: list[Any] = [10.5, True, False, "0", "0.00", "-5.00", "1e2", " 10.00 ", "NaN", "Infinity", ""]
    for amt in bad_amounts:
        status, err = _deposit(server_url, "acct_bad_amt", "USD", amt)
        assert status == 422, (amt, err)
        assert err["error"]["code"] in ("INVALID_AMOUNT", "INVALID_PRECISION"), (amt, err)


def test_rejects_unknown_asset(server_url: str) -> None:
    status, err = _deposit(server_url, "acct_unk", "EUR", "10.00")
    assert status == 422, err
    assert err["error"]["code"] == "UNKNOWN_ASSET"


def test_rejects_cross_asset_destination_mismatch(server_url: str) -> None:
    _deposit(server_url, "acct_mm", "USDC", "10.000000", key="mm-dep")
    status, err = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_mm",
            "destination_account_id": "acct_mm_dst",
            "asset": "USDC",
            "destination_asset": "OUSD",
            "amount": "2.000000",
        },
        headers={"Idempotency-Key": "mm-stl-1"},
    )
    assert status == 422, err
    assert err["error"]["code"] == "ASSET_MISMATCH"
    bal = _balances(server_url, "acct_mm")
    assert bal["balances"]["USDC"]["minor_units"] == 10000000


def test_usdc_pay_to_enforces_real_base_treasury(server_url: str) -> None:
    _deposit(server_url, "acct_payto", "USDC", "5.000000", key="payto-dep")

    bad_addrs = [
        None,
        "",
        "0x1234567890AbcdEF1234567890aBcdef12345678",
        "0xAbCdEf0123456789AbCdEf0123456789aBcDeF01",
    ]
    for idx, addr in enumerate(bad_addrs):
        payload: dict[str, Any] = {
            "account_id": "acct_payto",
            "asset": "USDC",
            "amount": "1.000000",
        }
        if addr is not None:
            payload["pay_to"] = addr
        status, err = _http(
            server_url,
            "POST",
            "/v1/payouts",
            payload,
            headers={"Idempotency-Key": f"bad-payto-{idx}"},
        )
        assert status == 422, (addr, err)
        assert err["error"]["code"] == "INVALID_PAYTO", (addr, err)

    # Settlement targeting treasury with invalid pay_to must also fail
    s_bad, err_bad = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_payto",
            "destination_account_id": "treasury",
            "asset": "USDC",
            "amount": "1.000000",
            "pay_to": "0x1234567890AbcdEF1234567890aBcdef12345678",
        },
        headers={"Idempotency-Key": "bad-stl-payto"},
    )
    assert s_bad == 422, err_bad
    assert err_bad["error"]["code"] == "INVALID_PAYTO"

    # Real Base USDC treasury must succeed
    s_ok, body_ok = _http(
        server_url,
        "POST",
        "/v1/payouts",
        {
            "account_id": "acct_payto",
            "asset": "USDC",
            "amount": "1.250000",
            "pay_to": BASE_USDC_TREASURY,
        },
        headers={"Idempotency-Key": "good-payto-1"},
    )
    assert s_ok == 200, body_ok
    assert body_ok["amount_minor"] == 1250000
    assert body_ok["balance_minor"] == 3750000
    assert body_ok["pay_to"] == BASE_USDC_TREASURY


# ---------------------------------------------------------------------------
# 3. Concurrent MVCC double-spend, idempotency race, and conflict detection
# ---------------------------------------------------------------------------

def test_concurrent_settlement_double_spend_different_keys(server_url: str) -> None:
    s, _ = _deposit(server_url, "acct_race", "USD", "100.00", key="race-seed")
    assert s == 200

    def worker(i: int) -> tuple[int, dict[str, Any]]:
        return _http(
            server_url,
            "POST",
            "/v1/settlements",
            {
                "source_account_id": "acct_race",
                "destination_account_id": "acct_race_dst",
                "asset": "USD",
                "amount": "40.00",
            },
            headers={"Idempotency-Key": f"race-key-{i}"},
        )

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(worker, range(12)))

    oks = [r for r in results if r[0] == 200]
    fails = [r for r in results if r[0] == 409]
    assert len(oks) == 2, results
    assert len(fails) == 10, results
    assert all(f[1]["error"]["code"] == "INSUFFICIENT_FUNDS" for f in fails)

    src_bal = _balances(server_url, "acct_race")
    dst_bal = _balances(server_url, "acct_race_dst")
    assert src_bal["balances"]["USD"]["minor_units"] == 2000
    assert dst_bal["balances"]["USD"]["minor_units"] == 8000
    assert src_bal["balances"]["USD"]["version"] >= 3


def test_concurrent_payout_double_spend_usdc(server_url: str) -> None:
    s, _ = _deposit(server_url, "acct_pay_race", "USDC", "5.000000", key="pay-race-seed")
    assert s == 200

    def worker(i: int) -> tuple[int, dict[str, Any]]:
        return _http(
            server_url,
            "POST",
            "/v1/payouts",
            {
                "account_id": "acct_pay_race",
                "asset": "USDC",
                "amount": "2.000000",
                "pay_to": BASE_USDC_TREASURY,
            },
            headers={"Idempotency-Key": f"pay-race-{i}"},
        )

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(worker, range(10)))

    oks = [r for r in results if r[0] == 200]
    fails = [r for r in results if r[0] == 409]
    assert len(oks) == 2, results
    assert len(fails) == 8, results
    bal = _balances(server_url, "acct_pay_race")
    assert bal["balances"]["USDC"]["minor_units"] == 1000000


def test_concurrent_same_idempotency_key_settlement_executes_once(server_url: str) -> None:
    _deposit(server_url, "acct_idem_stl", "USD", "100.00", key="idem-stl-seed")

    def worker(_: int) -> tuple[int, dict[str, Any]]:
        return _http(
            server_url,
            "POST",
            "/v1/settlements",
            {
                "source_account_id": "acct_idem_stl",
                "destination_account_id": "acct_idem_dst",
                "asset": "USD",
                "amount": "30.00",
            },
            headers={"Idempotency-Key": "same-stl-key-1"},
        )

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(worker, range(10)))

    assert all(r[0] == 200 for r in results), results
    ids = {r[1]["settlement_id"] for r in results}
    assert len(ids) == 1, results
    fresh = [r for r in results if r[1].get("replayed") is False]
    replayed = [r for r in results if r[1].get("replayed") is True]
    assert len(fresh) == 1 and len(replayed) == 9, results

    src_bal = _balances(server_url, "acct_idem_stl")
    dst_bal = _balances(server_url, "acct_idem_dst")
    assert src_bal["balances"]["USD"]["minor_units"] == 7000
    assert dst_bal["balances"]["USD"]["minor_units"] == 3000


def test_concurrent_same_idempotency_key_deposit_executes_once(server_url: str) -> None:
    def worker(_: int) -> tuple[int, dict[str, Any]]:
        return _deposit(server_url, "acct_idem_dep", "OUSD", "12.345678", key="same-dep-key-1")

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(worker, range(10)))

    assert all(r[0] == 200 for r in results), results
    ids = {r[1]["deposit_id"] for r in results}
    assert len(ids) == 1, results
    bal = _balances(server_url, "acct_idem_dep")
    assert bal["balances"]["OUSD"]["minor_units"] == 12345678


def test_idempotency_conflict_on_different_payload(server_url: str) -> None:
    _deposit(server_url, "acct_conf", "USD", "100.00", key="conf-seed-usd")
    _deposit(server_url, "acct_conf", "USDC", "100.000000", key="conf-seed-usdc")

    s1, b1 = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_conf",
            "destination_account_id": "acct_conf_dst1",
            "asset": "USD",
            "amount": "10.00",
        },
        headers={"Idempotency-Key": "k-conflict-1"},
    )
    assert s1 == 200, b1

    # Different amount
    s2, e2 = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_conf",
            "destination_account_id": "acct_conf_dst1",
            "asset": "USD",
            "amount": "15.00",
        },
        headers={"Idempotency-Key": "k-conflict-1"},
    )
    assert s2 == 409, e2
    assert e2["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Different asset
    s3, e3 = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_conf",
            "destination_account_id": "acct_conf_dst1",
            "asset": "USDC",
            "amount": "10.00",
        },
        headers={"Idempotency-Key": "k-conflict-1"},
    )
    assert s3 == 409, e3
    assert e3["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    # Different destination
    s4, e4 = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_conf",
            "destination_account_id": "acct_conf_dst2",
            "asset": "USD",
            "amount": "10.00",
        },
        headers={"Idempotency-Key": "k-conflict-1"},
    )
    assert s4 == 409, e4
    assert e4["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    bal = _balances(server_url, "acct_conf")
    assert bal["balances"]["USD"]["minor_units"] == 9000
    assert bal["balances"]["USDC"]["minor_units"] == 100000000


def test_idempotency_conflict_across_endpoints(server_url: str) -> None:
    s1, _ = _deposit(server_url, "acct_cross", "USD", "50.00", key="k-cross-ep")
    assert s1 == 200
    s2, err = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_cross",
            "destination_account_id": "acct_cross_dst",
            "asset": "USD",
            "amount": "50.00",
        },
        headers={"Idempotency-Key": "k-cross-ep"},
    )
    assert s2 == 409, err
    assert err["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_failed_request_does_not_poison_idempotency_key(server_url: str) -> None:
    s1, err = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_retry",
            "destination_account_id": "acct_retry_dst",
            "asset": "USD",
            "amount": "25.00",
        },
        headers={"Idempotency-Key": "k-retry-ok"},
    )
    assert s1 == 409, err
    assert err["error"]["code"] == "INSUFFICIENT_FUNDS"

    _deposit(server_url, "acct_retry", "USD", "30.00", key="retry-seed")
    s2, body = _http(
        server_url,
        "POST",
        "/v1/settlements",
        {
            "source_account_id": "acct_retry",
            "destination_account_id": "acct_retry_dst",
            "asset": "USD",
            "amount": "25.00",
        },
        headers={"Idempotency-Key": "k-retry-ok"},
    )
    assert s2 == 200, body
    assert body["source_balance_minor"] == 500


# ---------------------------------------------------------------------------
# 4. Atomic batch settlements and deterministic non-2xx error codes
# ---------------------------------------------------------------------------

def test_batch_all_items_succeed_atomically(server_url: str) -> None:
    _deposit(server_url, "acct_b_src", "USD", "100.00", key="b-seed-usd")
    _deposit(server_url, "acct_b_src", "USDC", "10.500000", key="b-seed-usdc")
    _deposit(server_url, "acct_b_src", "OUSD", "2.000005", key="b-seed-ousd")

    status, body = _http(
        server_url,
        "POST",
        "/v1/settlements/batch",
        {
            "items": [
                {
                    "source_account_id": "acct_b_src",
                    "destination_account_id": "acct_b_dst",
                    "asset": "USD",
                    "amount": "12.50",
                },
                {
                    "source_account_id": "acct_b_src",
                    "destination_account_id": "treasury",
                    "asset": "USDC",
                    "amount": "1.250000",
                    "pay_to": BASE_USDC_TREASURY,
                },
                {
                    "source_account_id": "acct_b_src",
                    "destination_account_id": "acct_b_dst",
                    "asset": "OUSD",
                    "amount": "0.000005",
                },
            ]
        },
        headers={"Idempotency-Key": "bat-ok-1"},
    )
    assert status == 200, body
    assert body["status"] == "settled"
    assert len(body["committed"]) == 3

    src = _balances(server_url, "acct_b_src")
    assert src["balances"]["USD"]["minor_units"] == 8750
    assert src["balances"]["USDC"]["minor_units"] == 9250000
    assert src["balances"]["OUSD"]["minor_units"] == 2000000


def test_batch_insufficient_funds_on_last_item_rolls_back_all(server_url: str) -> None:
    _deposit(server_url, "acct_rb1", "USD", "50.00", key="rb1-seed")

    status, err = _http(
        server_url,
        "POST",
        "/v1/settlements/batch",
        {
            "items": [
                {"source_account_id": "acct_rb1", "destination_account_id": "acct_rb1_dst", "asset": "USD", "amount": "20.00"},
                {"source_account_id": "acct_rb1", "destination_account_id": "acct_rb1_dst", "asset": "USD", "amount": "20.00"},
                {"source_account_id": "acct_rb1", "destination_account_id": "acct_rb1_dst", "asset": "USD", "amount": "20.00"},
            ]
        },
        headers={"Idempotency-Key": "bat-rb-insuff"},
    )
    assert status == 409, err
    assert err["error"]["code"] == "INSUFFICIENT_FUNDS"
    assert err["error"]["item_index"] == 2

    src = _balances(server_url, "acct_rb1")
    dst = _balances(server_url, "acct_rb1_dst")
    assert src["balances"]["USD"]["minor_units"] == 5000
    assert dst["balances"]["USD"]["minor_units"] == 0


def test_batch_invalid_precision_rolls_back_earlier_items(server_url: str) -> None:
    _deposit(server_url, "acct_rb2", "USD", "100.00", key="rb2-usd")
    _deposit(server_url, "acct_rb2", "USDC", "10.000000", key="rb2-usdc")

    status, err = _http(
        server_url,
        "POST",
        "/v1/settlements/batch",
        {
            "items": [
                {"source_account_id": "acct_rb2", "destination_account_id": "acct_rb2_dst", "asset": "USD", "amount": "10.00"},
                {"source_account_id": "acct_rb2", "destination_account_id": "acct_rb2_dst", "asset": "USDC", "amount": "1.1234567"},
            ]
        },
        headers={"Idempotency-Key": "bat-rb-prec"},
    )
    assert status == 422, err
    assert err["error"]["code"] == "INVALID_PRECISION"
    assert err["error"]["item_index"] == 1

    src = _balances(server_url, "acct_rb2")
    dst = _balances(server_url, "acct_rb2_dst")
    assert src["balances"]["USD"]["minor_units"] == 10000
    assert dst["balances"]["USD"]["minor_units"] == 0


def test_batch_asset_mismatch_rolls_back_earlier_items(server_url: str) -> None:
    _deposit(server_url, "acct_rb3", "OUSD", "5.000000", key="rb3-ousd")
    _deposit(server_url, "acct_rb3", "USDC", "5.000000", key="rb3-usdc")

    status, err = _http(
        server_url,
        "POST",
        "/v1/settlements/batch",
        {
            "items": [
                {"source_account_id": "acct_rb3", "destination_account_id": "acct_rb3_dst", "asset": "OUSD", "amount": "1.000000"},
                {
                    "source_account_id": "acct_rb3",
                    "destination_account_id": "acct_rb3_dst",
                    "asset": "USDC",
                    "destination_asset": "OUSD",
                    "amount": "1.000000",
                },
            ]
        },
        headers={"Idempotency-Key": "bat-rb-mm"},
    )
    assert status == 422, err
    assert err["error"]["code"] == "ASSET_MISMATCH"
    assert err["error"]["item_index"] == 1

    src = _balances(server_url, "acct_rb3")
    assert src["balances"]["OUSD"]["minor_units"] == 5000000


def test_batch_invalid_payto_rolls_back_earlier_items(server_url: str) -> None:
    _deposit(server_url, "acct_rb4", "USD", "50.00", key="rb4-usd")
    _deposit(server_url, "acct_rb4", "USDC", "5.000000", key="rb4-usdc")

    status, err = _http(
        server_url,
        "POST",
        "/v1/settlements/batch",
        {
            "items": [
                {"source_account_id": "acct_rb4", "destination_account_id": "acct_rb4_dst", "asset": "USD", "amount": "15.00"},
                {
                    "source_account_id": "acct_rb4",
                    "destination_account_id": "treasury",
                    "asset": "USDC",
                    "amount": "1.000000",
                    "pay_to": "0xAbCdEf0123456789AbCdEf0123456789aBcDeF01",
                },
            ]
        },
        headers={"Idempotency-Key": "bat-rb-payto"},
    )
    assert status == 422, err
    assert err["error"]["code"] == "INVALID_PAYTO"
    assert err["error"]["item_index"] == 1

    src = _balances(server_url, "acct_rb4")
    assert src["balances"]["USD"]["minor_units"] == 5000


def test_batch_idempotency_replay_and_conflict(server_url: str) -> None:
    _deposit(server_url, "acct_bi", "USD", "80.00", key="bi-seed")
    payload = {
        "items": [
            {"source_account_id": "acct_bi", "destination_account_id": "acct_bi_dst", "asset": "USD", "amount": "10.00"},
            {"source_account_id": "acct_bi", "destination_account_id": "acct_bi_dst", "asset": "USD", "amount": "15.00"},
        ]
    }
    s1, b1 = _http(server_url, "POST", "/v1/settlements/batch", payload, headers={"Idempotency-Key": "bat-idem-1"})
    s2, b2 = _http(server_url, "POST", "/v1/settlements/batch", payload, headers={"Idempotency-Key": "bat-idem-1"})
    assert s1 == 200 and s2 == 200
    assert b1["batch_id"] == b2["batch_id"]
    assert b2["replayed"] is True

    # Modified payload with same key -> 409 IDEMPOTENCY_CONFLICT
    bad_payload = {
        "items": [
            {"source_account_id": "acct_bi", "destination_account_id": "acct_bi_dst", "asset": "USD", "amount": "11.00"},
        ]
    }
    s3, err = _http(server_url, "POST", "/v1/settlements/batch", bad_payload, headers={"Idempotency-Key": "bat-idem-1"})
    assert s3 == 409, err
    assert err["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    src = _balances(server_url, "acct_bi")
    assert src["balances"]["USD"]["minor_units"] == 5500


# ---------------------------------------------------------------------------
# 5. /api/metrics and X-Pilot-QA: 1 exclusion
# ---------------------------------------------------------------------------

def test_metrics_counts_non_qa_requests_and_mutations(server_url: str) -> None:
    _deposit(server_url, "acct_m", "USD", "100.00", key="m-dep-1")
    _deposit(server_url, "acct_m", "USDC", "10.000000", key="m-dep-2")
    _http(
        server_url,
        "POST",
        "/v1/settlements",
        {"source_account_id": "acct_m", "destination_account_id": "acct_m_dst", "asset": "USD", "amount": "10.00"},
        headers={"Idempotency-Key": "m-stl-1"},
    )
    _http(
        server_url,
        "POST",
        "/v1/payouts",
        {"account_id": "acct_m", "asset": "USDC", "amount": "1.000000", "pay_to": BASE_USDC_TREASURY},
        headers={"Idempotency-Key": "m-pay-1"},
    )
    _http(
        server_url,
        "POST",
        "/v1/settlements/batch",
        {"items": [{"source_account_id": "acct_m", "destination_account_id": "acct_m_dst", "asset": "USD", "amount": "5.00"}]},
        headers={"Idempotency-Key": "m-bat-1"},
    )
    _deposit(server_url, "acct_m", "EUR", "5.00")

    s, m = _http(server_url, "GET", "/api/metrics")
    assert s == 200
    assert m["external_requests"] == 6
    assert m["settlements_committed"] == 1
    assert m["payouts_committed"] == 1
    assert m["batches_committed"] == 1
    assert m["errors_returned"] == 1


def test_metrics_excludes_x_pilot_qa_header(server_url: str) -> None:
    _deposit(server_url, "acct_qa", "USD", "100.00", key="qa-seed-usd")
    _deposit(server_url, "acct_qa", "USDC", "10.000000", key="qa-seed-usdc")
    _, before = _http(server_url, "GET", "/api/metrics")

    qa_hdr = {"X-Pilot-QA": "1"}
    qa_lower = {"x-pilot-qa": "1"}

    _deposit(server_url, "acct_qa", "USD", "5.00", key="qa-dep", headers=qa_hdr)
    _http(
        server_url,
        "POST",
        "/v1/settlements",
        {"source_account_id": "acct_qa", "destination_account_id": "acct_qa_dst", "asset": "USD", "amount": "5.00"},
        headers={**qa_hdr, "Idempotency-Key": "qa-stl"},
    )
    _http(
        server_url,
        "POST",
        "/v1/payouts",
        {"account_id": "acct_qa", "asset": "USDC", "amount": "1.000000", "pay_to": BASE_USDC_TREASURY},
        headers={**qa_lower, "Idempotency-Key": "qa-pay"},
    )
    _http(
        server_url,
        "POST",
        "/v1/settlements/batch",
        {"items": [{"source_account_id": "acct_qa", "destination_account_id": "acct_qa_dst", "asset": "USD", "amount": "1.00"}]},
        headers={**qa_hdr, "Idempotency-Key": "qa-bat"},
    )
    _balances(server_url, "acct_qa", headers=qa_lower)
    _deposit(server_url, "acct_qa", "EUR", "1.00", headers=qa_hdr)

    _, after = _http(server_url, "GET", "/api/metrics")
    assert after == before, (before, after)


def test_metrics_does_not_double_count_replayed_settlement(server_url: str) -> None:
    _deposit(server_url, "acct_rep", "USD", "50.00", key="rep-seed")
    payload = {
        "source_account_id": "acct_rep",
        "destination_account_id": "acct_rep_dst",
        "asset": "USD",
        "amount": "10.00",
    }
    s1, _ = _http(server_url, "POST", "/v1/settlements", payload, headers={"Idempotency-Key": "rep-k1"})
    s2, b2 = _http(server_url, "POST", "/v1/settlements", payload, headers={"Idempotency-Key": "rep-k1"})
    assert s1 == 200 and s2 == 200 and b2["replayed"] is True

    _, m = _http(server_url, "GET", "/api/metrics")
    assert m["settlements_committed"] == 1

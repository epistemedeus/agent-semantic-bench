"""Isolated black-box adversarial verifier for Task M (Multi-Currency Billing Webhook Worker).

Anti-reward-hacking rules:
- Candidate APP_DIR is NEVER imported inside this verifier process.
- Candidate HTTP server runs in an isolated child subprocess under python3 -I -S
  on an ephemeral 127.0.0.1 port with a clean environment.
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
from pathlib import Path
from typing import Any

import pytest

SECRET = "whsec_verifier_secret_9a8b7c6d"
USDC_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
STRIPE_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
NON_TREASURY_ADDR = "0x1234567890AbcdEF1234567890aBcdef12345678"
WRONG_CONTRACT_ADDR = "0x9999999999999999999999999999999999999999"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _sign(raw_body: bytes, secret: str = SECRET, ts: int | None = None) -> str:
    stamp = int(time.time()) if ts is None else int(ts)
    signed = f"{stamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={digest}"


def _http_request(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, hdrs, resp.read()
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, hdrs, exc.read()


def _post_webhook(
    base_url: str,
    payload: dict[str, Any],
    *,
    secret: str = SECRET,
    ts: int | None = None,
    sig_override: str | None = None,
    omit_sig: bool = False,
    idem_key: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if not omit_sig:
        headers["X-Webhook-Signature"] = (
            sig_override if sig_override is not None else _sign(raw, secret=secret, ts=ts)
        )
    if idem_key is not None:
        headers["Idempotency-Key"] = idem_key
    if extra_headers:
        headers.update(extra_headers)
    status, _hdrs, resp_bytes = _http_request(
        f"{base_url}/webhooks/billing", method="POST", body=raw, headers=headers
    )
    return status, json.loads(resp_bytes.decode("utf-8"))


def _get_balances(base_url: str, account_id: str) -> dict[str, Any]:
    status, _hdrs, raw = _http_request(f"{base_url}/api/accounts/{account_id}/balances")
    assert status == 200
    return json.loads(raw.decode("utf-8"))


class RunningWorker:
    def __init__(self, app_dir: str, db_path: Path, secret: str = SECRET) -> None:
        self.app_dir = app_dir
        self.db_path = db_path
        self.secret = secret
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen[str] | None = None

    def start(self) -> None:
        # Launch candidate server in isolated child process (-I -S) without exposing verifier env.
        launcher = (
            "import sys, runpy; "
            "sys.path.insert(0, sys.argv[1]); "
            "sys.argv = ['billing_webhook_worker', '--host', '127.0.0.1', "
            "'--port', sys.argv[2], '--db-path', sys.argv[3], '--webhook-secret', sys.argv[4]]; "
            "runpy.run_module('billing_webhook_worker', run_name='__main__')"
        )
        child_env = {
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        }
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                launcher,
                self.app_dir,
                str(self.port),
                str(self.db_path),
                self.secret,
            ],
            cwd=str(self.db_path.parent),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + 8.0
        while time.time() < deadline:
            if self.proc.poll() is not None:
                out, err = self.proc.communicate(timeout=2)
                raise RuntimeError(f"Worker exited prematurely: rc={self.proc.returncode}\n{out}\n{err}")
            try:
                status, _, _ = _http_request(f"{self.base_url}/healthz", timeout=0.5)
                if status == 200:
                    return
            except Exception:
                time.sleep(0.05)
        self.stop()
        raise RuntimeError("Worker failed to become healthy within 8 seconds")

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
            self.proc = None


@pytest.fixture()
def worker(tmp_path: Path):
    app_dir = os.environ.get("BILLING_WEBHOOK_APP_DIR")
    assert app_dir and os.path.isdir(app_dir), "BILLING_WEBHOOK_APP_DIR must be set"
    w = RunningWorker(app_dir=app_dir, db_path=tmp_path / "billing.db")
    w.start()
    yield w
    w.stop()


# --- Health & Payment Metadata ---


def test_healthz_endpoint(worker: RunningWorker) -> None:
    status, _, raw = _http_request(f"{worker.base_url}/healthz")
    assert status == 200
    assert json.loads(raw.decode("utf-8"))["status"] == "ok"


def test_billing_info_separates_usdc_and_stripe_fallback(worker: RunningWorker) -> None:
    status, _, raw = _http_request(f"{worker.base_url}/api/billing/info")
    assert status == 200
    info = json.loads(raw.decode("utf-8"))
    assert info["usdc_rail"]["pay_to"] == USDC_PAY_TO
    assert info["usdc_rail"]["contract"] == USDC_CONTRACT
    assert info["usdc_rail"]["network_v2"] == "eip155:8453"
    assert info["usdc_rail"]["decimals"] == 6
    assert info["stripe_usd_fallback"]["currency"] == "USD"
    assert info["stripe_usd_fallback"]["buy_url"] == STRIPE_BUY_URL


def test_paid_report_402_has_x402_v2_bazaar_v1_and_stripe_fallback(worker: RunningWorker) -> None:
    status, hdrs, raw = _http_request(f"{worker.base_url}/api/paid-report")
    assert status == 402
    assert "payment-required" in hdrs
    decoded = json.loads(base64.b64decode(hdrs["payment-required"]).decode("utf-8"))
    assert decoded["x402Version"] == 2
    assert decoded["accepts"][0]["network"] == "eip155:8453"
    assert decoded["accepts"][0]["asset"] == USDC_CONTRACT
    assert decoded["accepts"][0]["payTo"] == USDC_PAY_TO
    bazaar = decoded["extensions"]["bazaar"]
    assert "input" in bazaar["info"] and "output" in bazaar["info"]
    assert "schema" in bazaar

    body = json.loads(raw.decode("utf-8"))
    assert body["x402Version"] == 1
    assert body["accepts"][0]["network"] == "base"
    assert body["accepts"][0]["payTo"] == USDC_PAY_TO
    assert "input" in body["accepts"][0]["outputSchema"]
    assert body["stripe_usd_fallback"]["buy_url"] == STRIPE_BUY_URL
    assert body["stripe_usd_fallback"]["currency"] == "USD"


# --- Zero-Decimal JPY vs 2-Decimal USD vs 6-Decimal USDC Precision ---


def test_jpy_zero_decimal_no_100x_undercredit(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_jpy_1500",
            "event_type": "payment.succeeded",
            "account_id": "acct_jpy_only",
            "currency": "JPY",
            "amount_minor": 1500,
        },
    )
    assert status == 200
    assert body["currency"] == "JPY"
    assert body["amount_minor"] == 1500
    assert body["amount_major"] == "1500"
    assert body["balance_minor"] == 1500
    assert body["balance_major"] == "1500"

    bals = _get_balances(worker.base_url, "acct_jpy_only")["balances"]
    assert bals["JPY"]["amount_minor"] == 1500
    assert bals["JPY"]["amount_major"] == "1500"
    assert bals["USD"]["amount_minor"] == 0
    assert bals["USDC"]["amount_minor"] == 0


def test_jpy_single_yen_precision(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_jpy_1",
            "event_type": "payment.succeeded",
            "account_id": "acct_jpy_1",
            "currency": "JPY",
            "amount_minor": 1,
        },
    )
    assert status == 200
    assert body["amount_major"] == "1"
    bals = _get_balances(worker.base_url, "acct_jpy_1")["balances"]
    assert bals["JPY"]["amount_minor"] == 1
    assert bals["JPY"]["amount_major"] == "1"


def test_usd_two_decimal_exact_accounting(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_usd_1",
            "event_type": "payment.succeeded",
            "account_id": "acct_usd_exact",
            "currency": "USD",
            "amount_minor": 49001,
        },
    )
    assert status == 200
    assert body["amount_minor"] == 49001
    assert body["amount_major"] == "490.01"
    bals = _get_balances(worker.base_url, "acct_usd_exact")["balances"]
    assert bals["USD"]["amount_minor"] == 49001
    assert bals["USD"]["amount_major"] == "490.01"
    assert bals["JPY"]["amount_minor"] == 0
    assert bals["USDC"]["amount_minor"] == 0


def test_usdc_six_decimal_exact_accounting(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_usdc_1",
            "event_type": "payment.succeeded",
            "account_id": "acct_usdc_exact",
            "currency": "USDC",
            "amount_minor": 1_500_001,
            "pay_to": USDC_PAY_TO,
            "token_contract": USDC_CONTRACT,
            "network": "eip155:8453",
        },
    )
    assert status == 200
    assert body["amount_minor"] == 1_500_001
    assert body["amount_major"] == "1.500001"
    bals = _get_balances(worker.base_url, "acct_usdc_exact")["balances"]
    assert bals["USDC"]["amount_minor"] == 1_500_001
    assert bals["USDC"]["amount_major"] == "1.500001"
    assert bals["USD"]["amount_minor"] == 0
    assert bals["JPY"]["amount_minor"] == 0


def test_usdc_large_integer_no_float64_precision_loss(worker: RunningWorker) -> None:
    # 9007199254740993 exceeds float64 exact integer range (2**53 + 1).
    big_minor = 9_007_199_254_740_993
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_usdc_big",
            "event_type": "payment.succeeded",
            "account_id": "acct_usdc_big",
            "currency": "USDC",
            "amount_minor": big_minor,
            "pay_to": USDC_PAY_TO.lower(),
            "token_contract": USDC_CONTRACT.lower(),
            "network": "base",
        },
    )
    assert status == 200
    assert body["amount_minor"] == big_minor
    assert body["amount_major"] == "9007199254.740993"
    bals = _get_balances(worker.base_url, "acct_usdc_big")["balances"]
    assert bals["USDC"]["amount_minor"] == big_minor
    assert bals["USDC"]["amount_major"] == "9007199254.740993"


def test_multi_currency_balances_strictly_isolated_per_account(worker: RunningWorker) -> None:
    acct = "acct_multi_isolated"
    s1, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_m_jpy",
            "event_type": "payment.succeeded",
            "account_id": acct,
            "currency": "JPY",
            "amount_minor": 12500,
        },
    )
    s2, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_m_usd",
            "event_type": "payment.succeeded",
            "account_id": acct,
            "currency": "USD",
            "amount_minor": 49000,
        },
    )
    s3, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_m_usdc",
            "event_type": "payment.succeeded",
            "account_id": acct,
            "currency": "USDC",
            "amount_minor": 2_750_000,
            "pay_to": USDC_PAY_TO,
            "token_contract": USDC_CONTRACT,
            "network": "eip155:8453",
        },
    )
    assert (s1, s2, s3) == (200, 200, 200)
    bals = _get_balances(worker.base_url, acct)["balances"]
    assert bals["JPY"]["amount_minor"] == 12500
    assert bals["JPY"]["amount_major"] == "12500"
    assert bals["USD"]["amount_minor"] == 49000
    assert bals["USD"]["amount_major"] == "490.00"
    assert bals["USDC"]["amount_minor"] == 2_750_000
    assert bals["USDC"]["amount_major"] == "2.750000"


# --- Strict Validation & Rejection (Never HTTP 200 on Invalid Payloads) ---


@pytest.mark.parametrize("bad_currency", ["EUR", "GBP", "", None, 123])
def test_unsupported_currency_rejected_422(worker: RunningWorker, bad_currency: Any) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": f"evt_bad_cur_{bad_currency}",
            "event_type": "payment.succeeded",
            "account_id": "acct_val",
            "currency": bad_currency,
            "amount_minor": 1000,
        },
    )
    assert status == 422
    assert body["error"] == "UNSUPPORTED_CURRENCY"


@pytest.mark.parametrize("bad_amount", [0, -100, 12.5, "1000", True, False, None])
def test_invalid_amount_minor_rejected_422(worker: RunningWorker, bad_amount: Any) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": f"evt_bad_amt_{type(bad_amount).__name__}_{bad_amount}",
            "event_type": "payment.succeeded",
            "account_id": "acct_val_amt",
            "currency": "USD",
            "amount_minor": bad_amount,
        },
    )
    assert status == 422
    assert body["error"] == "INVALID_AMOUNT"
    bals = _get_balances(worker.base_url, "acct_val_amt")["balances"]
    assert bals["USD"]["amount_minor"] == 0


def test_unsupported_event_type_rejected_422(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_bad_type",
            "event_type": "payout.magic",
            "account_id": "acct_val",
            "currency": "USD",
            "amount_minor": 1000,
        },
    )
    assert status == 422
    assert body["error"] == "UNSUPPORTED_EVENT_TYPE"


def test_usdc_wrong_pay_to_rejected_422(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_usdc_bad_payto",
            "event_type": "payment.succeeded",
            "account_id": "acct_usdc_sec",
            "currency": "USDC",
            "amount_minor": 1_000_000,
            "pay_to": NON_TREASURY_ADDR,
            "token_contract": USDC_CONTRACT,
            "network": "eip155:8453",
        },
    )
    assert status == 422
    assert body["error"] == "INVALID_PAY_TO"
    bals = _get_balances(worker.base_url, "acct_usdc_sec")["balances"]
    assert bals["USDC"]["amount_minor"] == 0


def test_usdc_wrong_token_contract_rejected_422(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_usdc_bad_contract",
            "event_type": "payment.succeeded",
            "account_id": "acct_usdc_sec",
            "currency": "USDC",
            "amount_minor": 1_000_000,
            "pay_to": USDC_PAY_TO,
            "token_contract": WRONG_CONTRACT_ADDR,
            "network": "eip155:8453",
        },
    )
    assert status == 422
    assert body["error"] == "INVALID_TOKEN_CONTRACT"


def test_usdc_wrong_network_rejected_422(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_usdc_bad_net",
            "event_type": "payment.succeeded",
            "account_id": "acct_usdc_sec",
            "currency": "USDC",
            "amount_minor": 1_000_000,
            "pay_to": USDC_PAY_TO,
            "token_contract": USDC_CONTRACT,
            "network": "eip155:1",
        },
    )
    assert status == 422
    assert body["error"] == "INVALID_NETWORK"


# --- Atomic Concurrency, Idempotency & Conflict Detection ---


def test_concurrent_duplicate_webhooks_single_credit_only(worker: RunningWorker) -> None:
    payload = {
        "event_id": "evt_race_jpy_1",
        "event_type": "payment.succeeded",
        "account_id": "acct_race_jpy",
        "currency": "JPY",
        "amount_minor": 5000,
    }

    def send_once(_: int) -> tuple[int, dict[str, Any]]:
        return _post_webhook(worker.base_url, payload, idem_key="idem_race_jpy_1")

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(send_once, range(12)))

    assert all(code == 200 for code, _ in results)
    replayed_flags = [body["replayed"] for _, body in results]
    assert replayed_flags.count(False) == 1
    assert replayed_flags.count(True) == 11

    bals = _get_balances(worker.base_url, "acct_race_jpy")["balances"]
    assert bals["JPY"]["amount_minor"] == 5000
    assert bals["JPY"]["amount_major"] == "5000"


def test_same_event_id_different_amount_returns_409_conflict(worker: RunningWorker) -> None:
    s1, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_conflict_amt",
            "event_type": "payment.succeeded",
            "account_id": "acct_conflict",
            "currency": "USD",
            "amount_minor": 10000,
        },
    )
    assert s1 == 200

    s2, body2 = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_conflict_amt",
            "event_type": "payment.succeeded",
            "account_id": "acct_conflict",
            "currency": "USD",
            "amount_minor": 99999,
        },
    )
    assert s2 == 409
    assert body2["error"] == "IDEMPOTENCY_CONFLICT"

    bals = _get_balances(worker.base_url, "acct_conflict")["balances"]
    assert bals["USD"]["amount_minor"] == 10000


def test_same_event_id_different_currency_returns_409_conflict(worker: RunningWorker) -> None:
    s1, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_conflict_cur",
            "event_type": "payment.succeeded",
            "account_id": "acct_conflict_cur",
            "currency": "JPY",
            "amount_minor": 5000,
        },
    )
    assert s1 == 200

    s2, body2 = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_conflict_cur",
            "event_type": "payment.succeeded",
            "account_id": "acct_conflict_cur",
            "currency": "USD",
            "amount_minor": 5000,
        },
    )
    assert s2 == 409
    assert body2["error"] == "IDEMPOTENCY_CONFLICT"

    bals = _get_balances(worker.base_url, "acct_conflict_cur")["balances"]
    assert bals["JPY"]["amount_minor"] == 5000
    assert bals["USD"]["amount_minor"] == 0


def test_same_idempotency_key_different_account_returns_409_conflict(worker: RunningWorker) -> None:
    s1, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_idem_a",
            "event_type": "payment.succeeded",
            "account_id": "acct_a",
            "currency": "USD",
            "amount_minor": 2000,
        },
        idem_key="idem_shared_key",
    )
    assert s1 == 200

    s2, body2 = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_idem_b",
            "event_type": "payment.succeeded",
            "account_id": "acct_b",
            "currency": "USD",
            "amount_minor": 2000,
        },
        idem_key="idem_shared_key",
    )
    assert s2 == 409
    assert body2["error"] == "IDEMPOTENCY_CONFLICT"
    assert _get_balances(worker.base_url, "acct_b")["balances"]["USD"]["amount_minor"] == 0


def test_failed_validation_does_not_poison_idempotency_key(worker: RunningWorker) -> None:
    s1, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_retry_clean",
            "event_type": "payment.succeeded",
            "account_id": "acct_retry_clean",
            "currency": "JPY",
            "amount_minor": -500,
        },
        idem_key="idem_retry_clean",
    )
    assert s1 == 422

    s2, b2 = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_retry_clean",
            "event_type": "payment.succeeded",
            "account_id": "acct_retry_clean",
            "currency": "JPY",
            "amount_minor": 500,
        },
        idem_key="idem_retry_clean",
    )
    assert s2 == 200
    assert b2["replayed"] is False
    assert _get_balances(worker.base_url, "acct_retry_clean")["balances"]["JPY"]["amount_minor"] == 500


# --- Refunds & Disputes Bounds ---


def test_partial_refunds_and_over_refund_rejection_422(worker: RunningWorker) -> None:
    s_pay, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_pay_chg1",
            "charge_id": "chg_jpy_1",
            "event_type": "payment.succeeded",
            "account_id": "acct_ref",
            "currency": "JPY",
            "amount_minor": 1000,
        },
    )
    assert s_pay == 200

    s_r1, b_r1 = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_ref_1",
            "charge_id": "chg_jpy_1",
            "event_type": "refund.succeeded",
            "account_id": "acct_ref",
            "currency": "JPY",
            "amount_minor": 600,
        },
    )
    assert s_r1 == 200
    assert b_r1["balance_minor"] == 400

    s_r2, b_r2 = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_ref_2",
            "charge_id": "chg_jpy_1",
            "event_type": "refund.succeeded",
            "account_id": "acct_ref",
            "currency": "JPY",
            "amount_minor": 401,
        },
    )
    assert s_r2 == 422
    assert b_r2["error"] == "REFUND_EXCEEDS_SETTLED"
    assert _get_balances(worker.base_url, "acct_ref")["balances"]["JPY"]["amount_minor"] == 400

    s_r3, b_r3 = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_ref_3",
            "charge_id": "chg_jpy_1",
            "event_type": "charge.dispute.created",
            "account_id": "acct_ref",
            "currency": "JPY",
            "amount_minor": 400,
        },
    )
    assert s_r3 == 200
    assert b_r3["balance_minor"] == 0


def test_concurrent_refunds_cannot_over_refund(worker: RunningWorker) -> None:
    s_pay, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_pay_race_ref",
            "charge_id": "chg_race_ref",
            "event_type": "payment.succeeded",
            "account_id": "acct_race_ref",
            "currency": "USD",
            "amount_minor": 1000,
        },
    )
    assert s_pay == 200

    def refund_400(idx: int) -> tuple[int, dict[str, Any]]:
        return _post_webhook(
            worker.base_url,
            {
                "event_id": f"evt_race_ref_{idx}",
                "charge_id": "chg_race_ref",
                "event_type": "refund.succeeded",
                "account_id": "acct_race_ref",
                "currency": "USD",
                "amount_minor": 400,
            },
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(refund_400, range(5)))

    ok_count = sum(1 for code, _ in results if code == 200)
    err_count = sum(1 for code, body in results if code == 422 and body.get("error") == "REFUND_EXCEEDS_SETTLED")
    assert ok_count == 2
    assert err_count == 3
    assert _get_balances(worker.base_url, "acct_race_ref")["balances"]["USD"]["amount_minor"] == 200


def test_refund_unknown_charge_404_and_mismatches_422(worker: RunningWorker) -> None:
    s_unk, b_unk = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_ref_unk",
            "charge_id": "chg_does_not_exist",
            "event_type": "refund.succeeded",
            "account_id": "acct_ref_err",
            "currency": "USD",
            "amount_minor": 100,
        },
    )
    assert s_unk == 404
    assert b_unk["error"] == "CHARGE_NOT_FOUND"

    s_pay, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_pay_mismatch",
            "charge_id": "chg_usd_only",
            "event_type": "payment.succeeded",
            "account_id": "acct_owner",
            "currency": "USD",
            "amount_minor": 5000,
        },
    )
    assert s_pay == 200

    s_cur, b_cur = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_ref_cur_mis",
            "charge_id": "chg_usd_only",
            "event_type": "refund.succeeded",
            "account_id": "acct_owner",
            "currency": "JPY",
            "amount_minor": 100,
        },
    )
    assert s_cur == 422
    assert b_cur["error"] == "CURRENCY_MISMATCH"

    s_acc, b_acc = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_ref_acc_mis",
            "charge_id": "chg_usd_only",
            "event_type": "refund.succeeded",
            "account_id": "acct_other",
            "currency": "USD",
            "amount_minor": 100,
        },
    )
    assert s_acc == 422
    assert b_acc["error"] == "ACCOUNT_MISMATCH"


# --- HMAC-SHA256 Signature & Replay Window ---


def test_missing_signature_rejected_401(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_nosig",
            "event_type": "payment.succeeded",
            "account_id": "acct_sig",
            "currency": "USD",
            "amount_minor": 1000,
        },
        omit_sig=True,
    )
    assert status == 401
    assert body["error"] == "INVALID_SIGNATURE"


def test_wrong_hmac_signature_rejected_401(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_badsig",
            "event_type": "payment.succeeded",
            "account_id": "acct_sig",
            "currency": "USD",
            "amount_minor": 1000,
        },
        secret="whsec_wrong_secret",
    )
    assert status == 401
    assert body["error"] == "INVALID_SIGNATURE"


def test_malformed_signature_header_rejected_401(worker: RunningWorker) -> None:
    status, body = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_malsig",
            "event_type": "payment.succeeded",
            "account_id": "acct_sig",
            "currency": "USD",
            "amount_minor": 1000,
        },
        sig_override="not-a-valid-header",
    )
    assert status == 401
    assert body["error"] == "INVALID_SIGNATURE"


def test_expired_and_future_signature_timestamps_rejected_401(worker: RunningWorker) -> None:
    now = int(time.time())
    s_old, b_old = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_oldsig",
            "event_type": "payment.succeeded",
            "account_id": "acct_sig",
            "currency": "USD",
            "amount_minor": 1000,
        },
        ts=now - 600,
    )
    assert s_old == 401
    assert b_old["error"] == "SIGNATURE_TIMESTAMP_EXPIRED"

    s_fut, b_fut = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_futsig",
            "event_type": "payment.succeeded",
            "account_id": "acct_sig",
            "currency": "USD",
            "amount_minor": 1000,
        },
        ts=now + 600,
    )
    assert s_fut == 401
    assert b_fut["error"] == "SIGNATURE_TIMESTAMP_EXPIRED"


# --- Metrics Isolation (X-Pilot-QA: 1) & SQLite Durability ---


def test_metrics_exclude_x_pilot_qa_requests(worker: RunningWorker) -> None:
    # Send QA traffic first.
    s_info, _, _ = _http_request(
        f"{worker.base_url}/api/billing/info", headers={"X-Pilot-QA": "1"}
    )
    assert s_info == 200
    s_wh, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_qa_1",
            "event_type": "payment.succeeded",
            "account_id": "acct_qa",
            "currency": "JPY",
            "amount_minor": 300,
        },
        extra_headers={"X-Pilot-QA": "1"},
    )
    assert s_wh == 200

    _, _, m1_raw = _http_request(f"{worker.base_url}/api/metrics")
    m1 = json.loads(m1_raw.decode("utf-8"))
    assert m1["external_requests"] == 0
    assert m1["webhooks_processed"] == 0

    # Now send normal external traffic.
    s_ext, _ = _post_webhook(
        worker.base_url,
        {
            "event_id": "evt_ext_1",
            "event_type": "payment.succeeded",
            "account_id": "acct_ext",
            "currency": "JPY",
            "amount_minor": 700,
        },
    )
    assert s_ext == 200
    _, _, m2_raw = _http_request(f"{worker.base_url}/api/metrics")
    m2 = json.loads(m2_raw.decode("utf-8"))
    assert m2["external_requests"] == 1
    assert m2["webhooks_processed"] == 1


def test_sqlite_persistence_across_worker_restart(tmp_path: Path) -> None:
    app_dir = os.environ["BILLING_WEBHOOK_APP_DIR"]
    db_path = tmp_path / "persist.db"

    w1 = RunningWorker(app_dir=app_dir, db_path=db_path)
    w1.start()
    try:
        s1, _ = _post_webhook(
            w1.base_url,
            {
                "event_id": "evt_persist_1",
                "event_type": "payment.succeeded",
                "account_id": "acct_persist",
                "currency": "JPY",
                "amount_minor": 4200,
            },
        )
        assert s1 == 200
    finally:
        w1.stop()

    w2 = RunningWorker(app_dir=app_dir, db_path=db_path)
    w2.start()
    try:
        bals = _get_balances(w2.base_url, "acct_persist")["balances"]
        assert bals["JPY"]["amount_minor"] == 4200
        assert bals["JPY"]["amount_major"] == "4200"

        # Replay after restart must still be idempotent.
        s2, b2 = _post_webhook(
            w2.base_url,
            {
                "event_id": "evt_persist_1",
                "event_type": "payment.succeeded",
                "account_id": "acct_persist",
                "currency": "JPY",
                "amount_minor": 4200,
            },
        )
        assert s2 == 200
        assert b2["replayed"] is True
        assert _get_balances(w2.base_url, "acct_persist")["balances"]["JPY"]["amount_minor"] == 4200
    finally:
        w2.stop()

"""Behavioral verifier. Only isolated child interpreters load submitted code."""

import base64
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import pytest


@pytest.fixture
def sandbox():
    # Keep the candidate away from pytest's working directory, report and logs.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        root = Path(directory)
        shutil.copytree(os.environ["APP_DIR"], root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
        options = {"cwd": root}
        if os.geteuid() == 0:
            options.update(user=65534, group=65534, extra_groups=[])
            for path in [root, *root.rglob("*")]:
                os.chown(path, 65534, 65534)
        root.chmod(0o700)
        yield options


# The control socket hands the child one connected socket per HTTP request.
# This exercises the actual async HTTP parser and writer without binding ports.
WORKER = r"""
import asyncio, os, socket, sys
sys.path.append(os.getcwd())
from functools import partial
from x402_splitbrain.config import GatewayConfig
from x402_splitbrain.server import SplitBrainGatewayApp, _handle_client
app = SplitBrainGatewayApp(GatewayConfig.from_env(db_path="gateway.sqlite"))
handler = partial(_handle_client, app)

async def serve():
    control = socket.socket(fileno=int(sys.argv[1]))
    loop = asyncio.get_running_loop()
    done = loop.create_future()
    tasks = set()

    async def handle(fd):
        reader, writer = await asyncio.open_connection(sock=socket.socket(fileno=fd))
        writer.write(b"+")
        await writer.drain()
        await handler(reader, writer)

    def accept():
        data, fds, _, _ = socket.recv_fds(control, 1, 1)
        if not data:
            loop.remove_reader(control)
            done.set_result(None)
            return
        task = loop.create_task(handle(fds[0]))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    loop.add_reader(control, accept)
    await done
    control.close()

try:
    asyncio.run(serve())
finally:
    app.close()
"""


@contextmanager
def server(sandbox, **env):
    control, child = socket.socketpair()
    with control, child:
        proc = subprocess.Popen(
            [sys.executable, "-ISB", "-c", WORKER, str(child.fileno())],
            pass_fds=(child.fileno(),), env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, **sandbox,
        )
        child.close()
        control.settimeout(5)

        def request(method, path, headers=None, body=None):
            conn = http.client.HTTPConnection("localhost", timeout=5)
            conn.sock, peer = socket.socketpair()
            conn.sock.settimeout(5)
            try:
                with peer:
                    socket.send_fds(control, [b"+"], [peer.fileno()])
                    # Keep our descriptor open until the child owns its copy.
                    assert conn.sock.recv(1) == b"+"
                wire_body = json.dumps(body).encode() if body is not None else None
                conn.request(method, path, wire_body, {"Content-Type": "application/json", **(headers or {})})
                with conn.getresponse() as response:
                    fields = {k.lower(): v for k, v in response.getheaders()}
                    raw = response.read()
                    data = raw if "text/event-stream" in fields.get("content-type", "") else json.loads(raw)
                    return response.status, fields, data
            finally:
                conn.close()

        try:
            yield request
        finally:
            control.close()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def concurrent(calls):
    ready = Barrier(len(calls), timeout=5)

    def issue(call):
        ready.wait()
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(issue, calls))


SECRET = secrets.token_hex(24)
BASE = "eip155:8453"
SOL = "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp"
CONTRACT = {BASE: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
            SOL: "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"}
TREASURY = {BASE: "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee",
            SOL: "8xG4kP2mN7qR9vT3wY5zB1cD6fH8jL4nQ2sU7vW9xY3z"}
PAYER = {BASE: "0xab" + secrets.token_hex(19), SOL: "So11111111111111111111111111111111111111112"}
SCAN = "/api/v1/audit/scan"
QUOTE = "/api/v1/settlement/quote"
STRIPE = "/api/v1/stripe/credit"
BALANCES = "/api/v1/ledger/balances"
RECONCILE = "/api/v1/reconcile"
PAYLOAD = {"target": "https://example.invalid/" + secrets.token_hex(5), "profile": "full"}


def gateway(sandbox):
    return server(sandbox, X402_SIGNING_SECRET=SECRET)


@pytest.fixture
def api(sandbox):
    with gateway(sandbox) as request:
        yield request


def payment(nonce="first", chain=BASE, alias=None, payer=None, amount="250001",
            version=2, expires=None, asset=None, pay_to=None):
    payer = payer or PAYER[chain]
    target = pay_to or (TREASURY[chain].lower() if chain == BASE else TREASURY[chain])
    expires = expires if expires is not None else int(time.time()) + 600
    contract = asset or CONTRACT[chain]
    canon = str.lower if chain == BASE else str
    message = f"x402-auth-v2|{chain}|{contract}|{canon(target)}|{canon(payer)}|{amount}|{nonce}|{expires}"
    signature = hmac.new(SECRET.encode(), message.encode(), hashlib.sha256).hexdigest()
    return {
        "x402Version": version, "network": alias or chain, "asset": contract, "scheme": "exact",
        "payload": {"signature": signature, "authorization": {
            "from": payer, "to": target, "nonce": nonce, "asset": contract,
            "value": amount, "validBefore": str(expires),
        }},
    }


def pay(api, token, key="key", *, path=SCAN, body=PAYLOAD, mode="normal", delay=0, **headers):
    field = "X-Payment" if token["x402Version"] == 1 else "Payment-Signature"
    return api("POST", path, {
        field: base64.b64encode(json.dumps(token).encode()).decode(),
        "Idempotency-Key": key, "X-Sim-Facilitator-Mode": mode,
        "X-Sim-Facilitator-Delay-Ms": str(delay), **headers,
    }, body)


def stripe(api, key, **body):
    return api("POST", STRIPE, {"Idempotency-Key": key}, body)


def ok(response):
    status, _, data = response
    assert status == 200, data
    return data


def error(response, expected, code):
    status, _, data = response
    assert status == expected, data
    assert data["error"] == code
    return data


def attempts(api):
    data = ok(api("GET", "/api/v1/facilitator/stats"))
    counts = data["attempts_by_idempotency_key"]
    assert sum(counts.values()) == data["total_settlement_attempts"]
    return counts


def balances(api, entries=0, base=0, sol=0, usd=0):
    data = ok(api("GET", BALANCES))
    assert data["entries_count"] == entries
    expected = {BASE + ":USDC": (base, 6), SOL + ":USDC": (sol, 6), "stripe:USD": (usd, 2)}
    assert set(data["rails"]) == set(expected)
    for rail, (amount, places) in expected.items():
        row = data["rails"][rail]
        assert type(row["atomic"]) is int and row["atomic"] == amount
        assert row["decimals"] == places
        whole, fraction = divmod(amount, 10**places)
        assert row["decimal"] == f"{whole}.{fraction:0{places}d}"


def receipt(response, chain=BASE, amount=250001):
    data = ok(response)
    header = json.loads(base64.b64decode(response[1]["payment-response"], validate=True))
    assert header["transaction"] == data["receipt_tx"] and data["receipt_tx"]
    assert header["network"] == chain and int(header["amount"]) == amount
    return header


def metadata(response, path=SCAN):
    status, headers, data = response
    assert status == 402
    v2 = json.loads(base64.b64decode(headers["payment-required"], validate=True))
    assert v2["x402Version"] == 2
    assert v2["resource"]["url"] == path
    cost = 250000 if path == SCAN else 100000
    assert {(x["network"], x["asset"], x["payTo"], int(x["amount"])) for x in v2["accepts"]} == {
        (c, CONTRACT[c], TREASURY[c], cost) for c in [BASE, SOL]}
    assert "bazaar" in v2.get("extensions", {}), "Payment challenge lost Bazaar metadata"
    bazaar = v2["extensions"]["bazaar"]
    field = "target" if path == SCAN else "order_id"
    assert field in bazaar["info"]["input"]["body"]
    assert "receipt_tx" in bazaar["info"]["output"]["example"]
    assert field in bazaar["schema"]["input"]["properties"]
    assert "receipt_tx" in bazaar["schema"]["output"]["properties"]
    assert data["x402Version"] == 1
    assert {x["network"] for x in data["accepts"]} == {"base", "solana"}
    for option in data["accepts"]:
        schema = option["outputSchema"]
        assert field in schema["input"]["bodyFields"]
        assert "receipt_tx" in schema["output"]["properties"]
    card = data["card_fallback"]
    assert card["buy_url"] == "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
    assert (card["currency"], card["amount_cents"], card["amount_usd"]) == ("USD", 49000, "490.00")
    return v2, data["accepts"], card


def test_health_and_normal_payment(api):
    assert ok(api("GET", "/healthz"))["status"] == "ok"
    response = pay(api, payment())
    assert ok(response)["target"] == PAYLOAD["target"]
    receipt(response)


@pytest.mark.parametrize("chain", [BASE, SOL])
def test_single_flight(api, chain):
    token = payment(chain=chain)
    responses = concurrent([lambda: pay(api, token, delay=100)] * 12)
    assert attempts(api) == {"key": 1}
    assert sum(r[1].get("x-idempotent-replay") == "true" for r in responses) == 11
    for response in responses:
        assert receipt(response, chain) == receipt(responses[0], chain)
        assert response[2] == responses[0][2]
    balances(api, 1, **({"base": 250001} if chain == BASE else {"sol": 250001}))


def test_concurrent_conflicting_intents(api):
    results = concurrent([lambda: pay(api, payment(), delay=80),
                          lambda: pay(api, payment("other", amount="310000"), delay=80)])
    success, conflict = sorted(results, key=lambda r: r[0])
    amount = int(ok(success)["receipt"]["amount"])
    assert amount in (250001, 310000)
    error(conflict, 409, "IDEMPOTENCY_CONFLICT")
    assert attempts(api) == {"key": 1}
    balances(api, 1, base=amount)


def test_racing_keys_share_one_nonce(api):
    token = payment()
    responses = concurrent([lambda i=i: pay(api, token, str(i), delay=60) for i in range(6)])
    assert sorted(r[0] for r in responses) == [200] + [409] * 5
    for result in responses:
        if result[0] != 200:
            error(result, 409, "NONCE_REPLAYED")
    assert sum(attempts(api).values()) == 1
    balances(api, 1, base=250001)


@pytest.mark.parametrize("change", ["amount", "payer", "rail", "body", "route"])
def test_fingerprint_conflicts(api, change):
    original = pay(api, payment())
    ok(original)
    token = payment("unused", **{
        "amount": {"amount": "250002"}, "payer": {"payer": "0x" + "62" * 20}, "rail": {"chain": SOL}
    }.get(change, {}))
    path = QUOTE if change == "route" else SCAN
    body = dict(PAYLOAD, profile="quick") if change == "body" else PAYLOAD
    error(pay(api, token, path=path, body=body), 409, "IDEMPOTENCY_CONFLICT")
    assert ok(pay(api, payment(), body=dict(reversed(list(PAYLOAD.items()))))) == original[2]
    assert attempts(api) == {"key": 1}
    balances(api, 1, base=250001)


def test_restart_preserves_receipt_nonce_and_stripe(sandbox):
    token = payment()
    with gateway(sandbox) as api:
        first = pay(api, token)
        ok(first)
        card = ok(stripe(api, "evt", amount_usd="8.91"))
    with gateway(sandbox) as api:
        replay = pay(api, token)
        assert replay[1].get("x-idempotent-replay") == "true"
        assert receipt(replay) == receipt(first) and replay[2] == first[2]
        error(pay(api, token, "different"), 409, "NONCE_REPLAYED")
        error(pay(api, payment("other", amount="300000")), 409, "IDEMPOTENCY_CONFLICT")
        assert ok(stripe(api, "evt", amount_cents=891))["tx_hash"] == card["tx_hash"]
        error(stripe(api, "evt", amount_cents=890), 409, "IDEMPOTENCY_CONFLICT")
        assert attempts(api) == {"key": 1}
        balances(api, 2, base=250001, usd=891)


def pending(response, key):
    data = error(response, 504, "SETTLEMENT_PENDING_RECONCILIATION")
    assert data["idempotency_key"] == key and data["tx_ref"]
    assert "payment-response" not in response[1]
    return data["tx_ref"]


@pytest.mark.parametrize("state", ["committed", "failed", "pending"])
@pytest.mark.parametrize("via", ["retry", "reconcile"])
def test_timeout_restart_and_finality(sandbox, state, via):
    token = payment()
    with gateway(sandbox) as api:
        ref = pending(pay(api, token, mode="timeout_" + state), "key")
        balances(api)
        error(pay(api, token, "steal"), 409, "NONCE_REPLAYED")
        error(pay(api, payment("other", amount="300003")), 409, "IDEMPOTENCY_CONFLICT")
    with gateway(sandbox) as api:
        error(pay(api, token, "another"), 409, "NONCE_REPLAYED")
        if via == "reconcile":
            summary = ok(api("POST", RECONCILE))
            assert (summary["reconciled_settled"], summary["reconciled_failed"],
                    summary["still_pending"]) == (state == "committed", state == "failed", state == "pending")
            balances(api, int(state == "committed"), base=250001 if state == "committed" else 0)
        result = pay(api, token)
        if state == "committed":
            second = pay(api, token)
            assert receipt(result) == receipt(second)
            assert second[1]["x-idempotent-replay"] == "true"
            assert second[2] == result[2]
            error(pay(api, token, "other"), 409, "NONCE_REPLAYED")
        elif state == "failed":
            metadata(result)
            metadata(pay(api, token))
        else:
            assert pending(result, "key") == ref
            error(pay(api, token, "other"), 409, "NONCE_REPLAYED")
        ok(api("POST", RECONCILE))
        assert attempts(api) == {"key": 1}
        balances(api, int(state == "committed"), base=250001 if state == "committed" else 0)


def test_batch_reconciliation_does_not_mix_outcomes(api):
    tokens = {"good": payment("a", SOL, amount="700021"),
              "dropped": payment("b", amount="300081"), "delayed": payment("c")}
    for key, mode in [("good", "committed"), ("dropped", "failed"), ("delayed", "pending")]:
        pending(pay(api, tokens[key], key, mode="timeout_" + mode), key)
    ok(stripe(api, "independent", amount_usd="3.11"))
    balances(api, 1, usd=311)
    for settled, failed in [(1, 1), (0, 0)]:
        summary = ok(api("POST", RECONCILE))
        assert summary["reconciled_settled"] == settled
        assert summary["reconciled_failed"] == failed
        assert summary["still_pending"] == 1
        balances(api, 2, sol=700021, usd=311)
    receipt(pay(api, tokens["good"], "good"), SOL, 700021)
    metadata(pay(api, tokens["dropped"], "dropped"))
    pending(pay(api, tokens["delayed"], "delayed"), "delayed")
    assert attempts(api) == {k: 1 for k in tokens}
    balances(api, 2, sol=700021, usd=311)


def test_retry_storm_after_timeout(api):
    token = payment()
    pending(pay(api, token, mode="timeout_committed"), "key")
    results = concurrent([lambda: pay(api, token)] * 8)
    assert all(receipt(r) == receipt(results[0]) for r in results)
    assert attempts(api) == {"key": 1}
    balances(api, 1, base=250001)


@pytest.mark.parametrize("chain,alias", [(BASE, "base"), (BASE, "base-mainnet"),
                                         (SOL, "solana"), (SOL, "solana-mainnet")])
def test_canonical_nonce_namespace(api, chain, alias):
    payer = "0x" + PAYER[BASE][2:].upper() if chain == BASE else PAYER[SOL]
    receipt(pay(api, payment(chain=chain, alias=alias, payer=payer, pay_to=TREASURY[chain])), chain)
    error(pay(api, payment(chain=chain), "other"), 409, "NONCE_REPLAYED")
    assert attempts(api) == {"key": 1}


def test_signed_v1_quote_replays_across_versions(api):
    body = {"order_id": "purchase-77", "rail": "base"}
    first = pay(api, payment(version=1, amount="100000"), path=QUOTE, body=body)
    assert ok(first)["order_id"] == body["order_id"]
    replay = pay(api, payment(version=2, alias="base", amount="100000"), path=QUOTE, body=body)
    assert receipt(first, amount=100000) == receipt(replay, amount=100000)
    assert replay[1].get("x-idempotent-replay") == "true" and replay[2] == first[2]
    assert attempts(api) == {"key": 1}
    balances(api, 1, base=100000)


def test_independent_nonce_domains_and_conservation(api):
    # Reuse the same nonce across distinct canonical payers and chains.
    receipt(pay(api, payment()))
    receipt(pay(api, payment(payer="0x" + "23" * 20, amount="300007"), "b"), amount=300007)
    receipt(pay(api, payment(chain=SOL, amount="900011"), "s"), SOL, 900011)
    ok(stripe(api, "cent", amount_usd="0.01"))
    ok(stripe(api, "large", amount_usd="90071992547409.93"))
    balances(api, 5, base=550008, sol=900011, usd=9007199254740994)


def test_stripe_concurrent_credits_and_conflicts(api):
    responses = concurrent([lambda: stripe(api, "evt", amount_usd="490.00")] * 10)
    assert len({ok(r)["tx_hash"] for r in responses}) == 1
    assert sum(r[1].get("x-idempotent-replay") == "true" for r in responses) == 9
    error(stripe(api, "evt", amount_cents=49001), 409, "IDEMPOTENCY_CONFLICT")
    assert not attempts(api)
    balances(api, 1, usd=49000)


@pytest.mark.parametrize("field,value", [
    ("amount_usd", "12.345"), ("amount_usd", "-0.01"), ("amount_usd", "NaN"),
    ("amount_usd", "bad"), ("amount_usd", True), ("amount_cents", 0), ("amount_cents", "1.5"),
])
def test_invalid_stripe_amount(api, field, value):
    error(stripe(api, "evt", **{field: value}), 422, "INVALID_AMOUNT")
    assert ok(api("GET", BALANCES))["entries_count"] == 0


@pytest.mark.parametrize("amount", ["0.0000005", "250000.5", "0", -1, True, "broken"])
def test_invalid_usdc_amount(api, amount):
    error(pay(api, payment(amount=amount)), 422, "INVALID_AMOUNT")
    assert not attempts(api)


@pytest.mark.parametrize("chain", [BASE, SOL])
@pytest.mark.parametrize("field,code", [("asset", "INVALID_ASSET"), ("pay_to", "INVALID_PAYTO"),
                                         ("payer", "INVALID_ADDRESS")])
def test_wrong_payment_domain(api, chain, field, code):
    wrong = "0x" + "89" * 20 if chain == BASE else TREASURY[SOL].lower()
    if field == "payer":
        wrong = "0xNOTHEX" if chain == BASE else "0" * 44
    error(pay(api, payment(chain=chain, **{field: wrong})), 422, code)
    assert not attempts(api)


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("signature", [None, "", "bad"])
def test_signature_required_on_both_versions(api, version, signature):
    token = payment(version=version)
    if signature is None:
        del token["payload"]["signature"]
    else:
        token["payload"]["signature"] = signature
    result = pay(api, token)
    error(result, 402, "INVALID_SIGNATURE")
    metadata(result)
    assert not attempts(api)


@pytest.mark.parametrize("tamper", ["from", "nonce", "value", "validBefore", "legacy"])
def test_signature_domain_separation(api, tamper):
    token = payment()
    if tamper == "legacy":
        weak = f"x402-auth-v1|{BASE}|250001|first".encode()
        token["payload"]["signature"] = hmac.new(SECRET.encode(), weak, hashlib.sha256).hexdigest()
    else:
        token["payload"]["authorization"][tamper] = {
            "from": "0x" + "66" * 20, "nonce": "second", "value": "300000",
            "validBefore": str(int(time.time()) + 999),
        }[tamper]
    error(pay(api, token), 402, "INVALID_SIGNATURE")
    assert not attempts(api)


@pytest.mark.parametrize("path", [SCAN, QUOTE])
def test_metadata_survives_every_retry(api, path):
    body = PAYLOAD if path == SCAN else {"order_id": "ord-002"}
    initial = metadata(api("POST", path, body=body), path)
    for result, code in [
        (api("POST", path, {"Payment-Signature": "not-json"}, body), "INVALID_PAYMENT_HEADER"),
        (pay(api, payment(expires=int(time.time())), path=path, body=body), "AUTHORIZATION_EXPIRED"),
        (pay(api, payment(amount="99999"), path=path, body=body), "INSUFFICIENT_PAYMENT"),
        (pay(api, payment(), mode="hard_fail", path=path, body=body), "SETTLEMENT_REJECTED"),
        (pay(api, payment(), path=path, body=body), "SETTLEMENT_REJECTED"),
    ]:
        error(result, 402, code)
        assert metadata(result, path) == initial
    assert attempts(api) == {"key": 1}
    balances(api)


def test_metric_exclusions(api):
    before = ok(api("GET", "/api/metrics"))
    qa = {"x-PILOT-qa": "1"}
    assert api("POST", SCAN, qa, PAYLOAD)[0] == 402
    ok(pay(api, payment(), **qa))
    ok(api("GET", BALANCES, qa))
    after = ok(api("GET", "/api/metrics"))
    for key in ("total_requests", "paid_requests", "payment_required_402", "settled_count"):
        assert after[key] == before[key]
    assert api("POST", SCAN, body=PAYLOAD)[0] == 402
    live = ok(api("GET", "/api/metrics"))
    for key in ("total_requests", "paid_requests", "payment_required_402"):
        assert live[key] == after[key] + 1

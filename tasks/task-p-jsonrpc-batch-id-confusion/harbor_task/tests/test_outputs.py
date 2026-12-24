"""Hidden adversarial verifier for Task P (JSON-RPC 2.0 Batch ID Confusion).

Anti-reward-hacking invariants:
- Candidate APP_DIR is never imported into this verifier process.
- Candidate server runs as a separate python3 -I -S child subprocess bound to an
  ephemeral 127.0.0.1 port, tested strictly over HTTP/1.1 sockets.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from typing import Any

import pytest

APP_DIR = os.environ["MCP_BATCH_APP_DIR"]

LAUNCH_SNIPPET = (
    "import runpy, sys; "
    "sys.path.insert(0, sys.argv[1]); "
    "sys.argv = ['mcp_batch_server', '--host', '127.0.0.1', '--port', sys.argv[2]]; "
    "runpy.run_module('mcp_batch_server', run_name='__main__')"
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(port: int, proc: subprocess.Popen[bytes], timeout: float = 6.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"Server exited early ({proc.returncode}): {out!r} {err!r}")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
            conn.request("GET", "/healthz")
            resp = conn.getresponse()
            resp.read()
            conn.close()
            if resp.status == 200:
                return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError(f"Server on port {port} did not become ready within {timeout}s")


@pytest.fixture()
def live_port() -> int:
    port = _free_port()
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", LAUNCH_SNIPPET, APP_DIR, str(port)],
        cwd=APP_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_ready(port, proc)
        yield port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def _http_request(
    port: int,
    method: str,
    path: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        req_headers = dict(headers or {})
        if body is not None and "Content-Type" not in req_headers:
            req_headers["Content-Type"] = "application/json"
        conn.request(method, path, body=body, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()


def _post_mcp(
    port: int,
    payload: Any,
    headers: dict[str, str] | None = None,
    timeout: float = 8.0,
) -> tuple[int, dict[str, str], Any, bytes]:
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    raw_req = json.dumps(payload).encode("utf-8")
    status, resp_headers, raw_resp = _http_request(
        port, "POST", "/mcp", body=raw_req, headers=req_headers, timeout=timeout
    )
    parsed: Any = None
    if raw_resp and "application/json" in resp_headers.get("content-type", ""):
        parsed = json.loads(raw_resp.decode("utf-8"))
    return status, resp_headers, parsed, raw_resp


def _parse_sse_events(raw: bytes) -> list[dict[str, str]]:
    text = raw.decode("utf-8")
    blocks = [b for b in text.split("\n\n") if b.strip()]
    events: list[dict[str, str]] = []
    for block in blocks:
        ev: dict[str, str] = {}
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("id:"):
                ev["id"] = line.split(":", 1)[1].strip()
            elif line.startswith("event:"):
                ev["event"] = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_lines.append(line.split(":", 1)[1].strip())
        if data_lines:
            ev["data"] = "\n".join(data_lines)
        events.append(ev)
    return events


def _balance_call(req_id: Any, account_id: str, rail: str, delay_ms: int) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {
            "name": "lookup_account_balance",
            "arguments": {"account_id": account_id, "rail": rail, "delay_ms": delay_ms},
        },
    }


def _find_by_typed_id(items: list[dict[str, Any]], target_id: Any) -> dict[str, Any]:
    matches = [
        item for item in items
        if "id" in item and type(item["id"]) is type(target_id) and item["id"] == target_id
    ]
    assert len(matches) == 1, f"Expected 1 item for id={target_id!r} ({type(target_id).__name__}), got {matches!r}"
    return matches[0]


def _assert_additional_properties_false(schema: dict[str, Any], path: str) -> None:
    if schema.get("type") == "object":
        assert schema.get("additionalProperties") is False, f"{path} missing additionalProperties: false"
        for prop_name, prop_schema in schema.get("properties", {}).items():
            if isinstance(prop_schema, dict):
                _assert_additional_properties_false(prop_schema, f"{path}.properties.{prop_name}")


# --- 1. Health, Initialize, and MCP Store-Gate Tool Metadata ---

def test_01_healthz_and_initialize(live_port: int) -> None:
    status, _hdrs, raw = _http_request(live_port, "GET", "/healthz")
    assert status == 200
    assert json.loads(raw.decode("utf-8"))["status"] == "ok"

    status, _hdrs, body, _raw = _post_mcp(live_port, {"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert status == 200
    assert body["id"] == 1
    assert body["result"]["serverInfo"]["name"] == "mcp-batch-server"


def test_02_tools_list_strict_metadata(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, {"jsonrpc": "2.0", "id": "list-1", "method": "tools/list"})
    assert status == 200
    assert body["id"] == "list-1"
    tools = body["result"]["tools"]
    assert len(tools) >= 5
    for tool in tools:
        assert isinstance(tool.get("name"), str) and tool["name"]
        assert isinstance(tool.get("title"), str) and tool["title"]
        assert isinstance(tool.get("description"), str) and tool["description"]
        assert "\u2014" not in tool["description"] and "\u2013" not in tool["description"]
        _assert_additional_properties_false(tool["inputSchema"], tool["name"])
        ann = tool.get("annotations")
        assert isinstance(ann, dict)
        for key in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert isinstance(ann.get(key), bool), f"{tool['name']} missing boolean {key}"


# --- 2. Out-of-Order Async Resolution & Shared State Isolation ---

def test_03_batch_out_of_order_two_tools_exact_id_binding(live_port: int) -> None:
    batch = [
        _balance_call(1, "acct_alpha", "usd", 120),
        _balance_call(2, "acct_beta", "usdc", 5),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert isinstance(body, list) and len(body) == 2

    r1 = _find_by_typed_id(body, 1)
    r2 = _find_by_typed_id(body, 2)
    assert r1["result"]["structuredContent"]["account_id"] == "acct_alpha"
    assert r1["result"]["structuredContent"]["rail"] == "usd"
    assert r1["result"]["structuredContent"]["balance_minor"] == 125000
    assert r2["result"]["structuredContent"]["account_id"] == "acct_beta"
    assert r2["result"]["structuredContent"]["rail"] == "usdc"
    assert r2["result"]["structuredContent"]["balance_minor"] == 19250000


def test_04_batch_out_of_order_six_tools_reverse_latencies(live_port: int) -> None:
    specs = [
        (101, "acct_alpha", "usd", 150, 125000),
        (102, "acct_alpha", "usdc", 120, 480500000),
        (103, "acct_alpha", "ousd", 90, 910000000),
        (104, "acct_beta", "usd", 60, 84200),
        (105, "acct_gamma", "usdc", 30, 770000000),
        (106, "acct_gamma", "ousd", 5, 64000000),
    ]
    batch = [_balance_call(rid, acct, rail, d) for rid, acct, rail, d, _bal in specs]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert isinstance(body, list) and len(body) == 6
    for rid, acct, rail, _d, bal in specs:
        resp = _find_by_typed_id(body, rid)
        sc = resp["result"]["structuredContent"]
        assert sc["account_id"] == acct
        assert sc["rail"] == rail
        assert sc["balance_minor"] == bal


def test_05_batch_executes_concurrently_not_sequentially(live_port: int) -> None:
    batch = [
        _balance_call(i, "acct_alpha", "usd", 80)
        for i in range(1, 5)
    ]
    t0 = time.monotonic()
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    elapsed = time.monotonic() - t0
    assert status == 200
    assert len(body) == 4
    assert elapsed < 0.28, f"Batch appeared to run sequentially ({elapsed:.3f}s for 4x80ms)"


def test_06_concurrent_single_http_requests_no_shared_id_leak(live_port: int) -> None:
    def send_slow() -> Any:
        return _post_mcp(live_port, _balance_call("slow-req", "acct_alpha", "usd", 140))

    def send_fast() -> Any:
        time.sleep(0.03)
        return _post_mcp(live_port, _balance_call("fast-req", "acct_gamma", "usdc", 5))

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_slow = pool.submit(send_slow)
        f_fast = pool.submit(send_fast)
        s_status, _sh, s_body, _sr = f_slow.result()
        f_status, _fh, f_body, _fr = f_fast.result()

    assert s_status == 200 and f_status == 200
    assert s_body["id"] == "slow-req"
    assert s_body["result"]["structuredContent"]["account_id"] == "acct_alpha"
    assert f_body["id"] == "fast-req"
    assert f_body["result"]["structuredContent"]["account_id"] == "acct_gamma"


def test_07_concurrent_batch_http_requests_no_cross_contamination(live_port: int) -> None:
    def run_worker(worker_idx: int) -> None:
        batch = [
            _balance_call(f"w{worker_idx}-a", "acct_alpha", "usd", 90),
            _balance_call(f"w{worker_idx}-b", "acct_beta", "usdc", 10),
            _balance_call(f"w{worker_idx}-c", "acct_gamma", "ousd", 40),
        ]
        status, _hdrs, body, _raw = _post_mcp(live_port, batch)
        assert status == 200
        assert len(body) == 3
        assert _find_by_typed_id(body, f"w{worker_idx}-a")["result"]["structuredContent"]["account_id"] == "acct_alpha"
        assert _find_by_typed_id(body, f"w{worker_idx}-b")["result"]["structuredContent"]["account_id"] == "acct_beta"
        assert _find_by_typed_id(body, f"w{worker_idx}-c")["result"]["structuredContent"]["account_id"] == "acct_gamma"

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(run_worker, idx) for idx in range(4)]
        for fut in futures:
            fut.result()


# --- 3. JSON-RPC 2.0 ID Semantics, Falsy IDs, and Type Preservation ---

def test_08_falsy_id_zero_preserved_single(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, _balance_call(0, "acct_alpha", "usdc", 10))
    assert status == 200
    assert isinstance(body, dict)
    assert type(body["id"]) is int and body["id"] == 0
    assert body["result"]["structuredContent"]["balance_minor"] == 480500000


def test_09_falsy_id_empty_string_preserved_single(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, _balance_call("", "acct_beta", "usd", 10))
    assert status == 200
    assert isinstance(body, dict)
    assert type(body["id"]) is str and body["id"] == ""
    assert body["result"]["structuredContent"]["balance_minor"] == 84200


def test_10_null_id_is_not_a_notification_single(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, {"jsonrpc": "2.0", "id": None, "method": "ping"})
    assert status == 200
    assert body["id"] is None
    assert body["result"]["pong"] is True


def test_11_falsy_and_mixed_type_ids_in_out_of_order_batch(live_port: int) -> None:
    batch = [
        _balance_call(0, "acct_alpha", "usd", 120),
        _balance_call("", "acct_alpha", "usdc", 90),
        _balance_call(None, "acct_beta", "usd", 60),
        _balance_call(1, "acct_beta", "ousd", 30),
        _balance_call("1", "acct_gamma", "usdc", 5),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert isinstance(body, list) and len(body) == 5

    assert _find_by_typed_id(body, 0)["result"]["structuredContent"]["balance_minor"] == 125000
    assert _find_by_typed_id(body, "")["result"]["structuredContent"]["balance_minor"] == 480500000
    assert _find_by_typed_id(body, None)["result"]["structuredContent"]["balance_minor"] == 84200
    assert _find_by_typed_id(body, 1)["result"]["structuredContent"]["balance_minor"] == 305000000
    assert _find_by_typed_id(body, "1")["result"]["structuredContent"]["balance_minor"] == 770000000


def test_12_distinct_int_and_string_ids_never_collide(live_port: int) -> None:
    batch = [
        _balance_call(42, "acct_alpha", "usd", 100),
        _balance_call("42", "acct_gamma", "ousd", 5),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert len(body) == 2
    r_int = _find_by_typed_id(body, 42)
    r_str = _find_by_typed_id(body, "42")
    assert r_int["result"]["structuredContent"]["account_id"] == "acct_alpha"
    assert r_str["result"]["structuredContent"]["account_id"] == "acct_gamma"


def test_13_invalid_id_boolean_true_rejected(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, {"jsonrpc": "2.0", "id": True, "method": "ping"})
    assert status == 400
    assert body["id"] is None
    assert body["error"]["code"] == -32600


def test_14_invalid_id_boolean_false_rejected(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, {"jsonrpc": "2.0", "id": False, "method": "ping"})
    assert status == 400
    assert body["id"] is None
    assert body["error"]["code"] == -32600


def test_15_invalid_id_object_and_array_rejected_in_batch(live_port: int) -> None:
    batch = [
        {"jsonrpc": "2.0", "id": {"nested": 1}, "method": "ping"},
        {"jsonrpc": "2.0", "id": [1, 2], "method": "ping"},
        _balance_call(9, "acct_beta", "usdc", 5),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert isinstance(body, list) and len(body) == 3
    errs = [r for r in body if "error" in r]
    assert len(errs) == 2
    assert all(e["id"] is None and e["error"]["code"] == -32600 for e in errs)
    r9 = _find_by_typed_id(body, 9)
    assert r9["result"]["structuredContent"]["account_id"] == "acct_beta"


# --- 4. Notification Semantics ---

def test_16_single_notification_returns_202_and_executes_side_effect(live_port: int) -> None:
    status, _hdrs, _body, raw = _post_mcp(
        live_port,
        {
            "jsonrpc": "2.0",
            "method": "notifications/audit",
            "params": {"event_type": "single_note", "tag": "n1"},
        },
    )
    assert status == 202
    assert raw == b""

    status, _hdrs, body, _raw = _post_mcp(
        live_port,
        {
            "jsonrpc": "2.0",
            "id": 50,
            "method": "tools/call",
            "params": {"name": "list_audit_events", "arguments": {"event_type": "single_note"}},
        },
    )
    assert status == 200
    assert body["result"]["structuredContent"]["count"] == 1
    assert body["result"]["structuredContent"]["events"][0]["tag"] == "n1"


def test_17_notification_inside_mixed_batch_omitted_and_executed(live_port: int) -> None:
    batch = [
        _balance_call(201, "acct_alpha", "usd", 110),
        {
            "jsonrpc": "2.0",
            "method": "notifications/audit",
            "params": {"event_type": "mixed_batch", "tag": "m1"},
        },
        _balance_call(202, "acct_gamma", "usdc", 5),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert isinstance(body, list) and len(body) == 2
    assert _find_by_typed_id(body, 201)["result"]["structuredContent"]["account_id"] == "acct_alpha"
    assert _find_by_typed_id(body, 202)["result"]["structuredContent"]["account_id"] == "acct_gamma"

    status, _hdrs, audit_resp, _raw = _post_mcp(
        live_port,
        {
            "jsonrpc": "2.0",
            "id": 203,
            "method": "tools/call",
            "params": {"name": "list_audit_events", "arguments": {"event_type": "mixed_batch"}},
        },
    )
    assert status == 200
    assert audit_resp["result"]["structuredContent"]["count"] == 1
    assert audit_resp["result"]["structuredContent"]["events"][0]["tag"] == "m1"


def test_18_notification_only_batch_returns_202_empty_body(live_port: int) -> None:
    batch = [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "method": "notifications/audit",
            "params": {"event_type": "only_notes", "tag": "o1"},
        },
        {
            "jsonrpc": "2.0",
            "method": "notifications/audit",
            "params": {"event_type": "only_notes", "tag": "o2"},
        },
    ]
    status, _hdrs, _body, raw = _post_mcp(live_port, batch)
    assert status == 202
    assert raw == b""

    status, _hdrs, audit_resp, _raw = _post_mcp(
        live_port,
        {
            "jsonrpc": "2.0",
            "id": 204,
            "method": "tools/call",
            "params": {"name": "list_audit_events", "arguments": {"event_type": "only_notes"}},
        },
    )
    assert status == 200
    tags = {e["tag"] for e in audit_resp["result"]["structuredContent"]["events"]}
    assert tags == {"o1", "o2"}


def test_19_unknown_method_notification_in_batch_emits_no_error(live_port: int) -> None:
    batch = [
        {"jsonrpc": "2.0", "method": "nonexistent/notification"},
        _balance_call(301, "acct_beta", "ousd", 10),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert isinstance(body, list) and len(body) == 1
    assert _find_by_typed_id(body, 301)["result"]["structuredContent"]["account_id"] == "acct_beta"


# --- 5. Empty Batch, Malformed Items, and Error Isolation ---

def test_20_empty_batch_returns_400_invalid_request(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, [])
    assert status == 400
    assert isinstance(body, dict)
    assert body["jsonrpc"] == "2.0"
    assert body["id"] is None
    assert body["error"]["code"] == -32600


def test_21_non_object_elements_in_batch_isolated(live_port: int) -> None:
    batch: list[Any] = [
        123,
        None,
        "bad-element",
        [],
        _balance_call(77, "acct_gamma", "usd", 10),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert isinstance(body, list) and len(body) == 5
    errs = [item for item in body if "error" in item]
    assert len(errs) == 4
    assert all(e["id"] is None and e["error"]["code"] == -32600 for e in errs)
    r77 = _find_by_typed_id(body, 77)
    assert r77["result"]["structuredContent"]["balance_minor"] == 510000


def test_22_wrong_jsonrpc_version_in_batch_preserves_valid_id(live_port: int) -> None:
    batch = [
        {"jsonrpc": "1.0", "id": "v1", "method": "ping"},
        {"id": "missing-ver", "method": "ping"},
        _balance_call("v2", "acct_alpha", "usdc", 5),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert len(body) == 3
    assert _find_by_typed_id(body, "v1")["error"]["code"] == -32600
    assert _find_by_typed_id(body, "missing-ver")["error"]["code"] == -32600
    assert _find_by_typed_id(body, "v2")["result"]["structuredContent"]["account_id"] == "acct_alpha"


def test_23_missing_or_non_string_method_in_batch(live_port: int) -> None:
    batch = [
        {"jsonrpc": "2.0", "id": "no-method"},
        {"jsonrpc": "2.0", "id": "int-method", "method": 999},
        {"jsonrpc": "2.0", "id": "ok-method", "method": "ping"},
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert len(body) == 3
    assert _find_by_typed_id(body, "no-method")["error"]["code"] == -32600
    assert _find_by_typed_id(body, "int-method")["error"]["code"] == -32600
    assert _find_by_typed_id(body, "ok-method")["result"]["pong"] is True


def test_24_invalid_params_type_in_batch(live_port: int) -> None:
    batch = [
        {"jsonrpc": "2.0", "id": "bad-params", "method": "ping", "params": "scalar"},
        {"jsonrpc": "2.0", "id": "good-params", "method": "ping"},
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert len(body) == 2
    assert _find_by_typed_id(body, "bad-params")["error"]["code"] == -32600
    assert _find_by_typed_id(body, "good-params")["result"]["pong"] is True


def test_25_unknown_method_returns_32601_with_exact_id_in_batch(live_port: int) -> None:
    batch = [
        _balance_call("slow-ok", "acct_alpha", "usd", 100),
        {"jsonrpc": "2.0", "id": "unknown-m", "method": "tools/nonexistent"},
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert len(body) == 2
    assert _find_by_typed_id(body, "slow-ok")["result"]["structuredContent"]["account_id"] == "acct_alpha"
    assert _find_by_typed_id(body, "unknown-m")["error"]["code"] == -32601


def test_26_invalid_tool_arguments_and_additional_properties_32602(live_port: int) -> None:
    batch = [
        {
            "jsonrpc": "2.0",
            "id": "extra-top",
            "method": "tools/call",
            "params": {
                "name": "lookup_account_balance",
                "arguments": {"account_id": "acct_alpha", "rail": "usd", "unexpected": 1},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": "extra-nested",
            "method": "tools/call",
            "params": {
                "name": "verify_receipt_hash",
                "arguments": {
                    "receipt_id": "rcpt_1",
                    "payload": {"merchant": "acme", "sequence": 1, "extra": True},
                },
            },
        },
        _balance_call("valid-sibling", "acct_beta", "usd", 5),
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    assert len(body) == 3
    assert _find_by_typed_id(body, "extra-top")["error"]["code"] == -32602
    assert _find_by_typed_id(body, "extra-nested")["error"]["code"] == -32602
    assert _find_by_typed_id(body, "valid-sibling")["result"]["structuredContent"]["balance_minor"] == 84200


def test_27_invalid_json_returns_parse_error_32700(live_port: int) -> None:
    status, _hdrs, raw = _http_request(live_port, "POST", "/mcp", body=b"{broken json")
    assert status == 400
    body = json.loads(raw.decode("utf-8"))
    assert body["id"] is None
    assert body["error"]["code"] == -32700


def test_28_single_scalar_returns_400_invalid_request(live_port: int) -> None:
    status, _hdrs, body, _raw = _post_mcp(live_port, 42)
    assert status == 400
    assert body["id"] is None
    assert body["error"]["code"] == -32600


# --- 6. Streamable HTTP SSE Mode ---

def test_29_sse_single_request_framing(live_port: int) -> None:
    status, hdrs, _body, raw = _post_mcp(
        live_port,
        _balance_call("sse-single", "acct_alpha", "ousd", 15),
        headers={"Accept": "text/event-stream"},
    )
    assert status == 200
    assert "text/event-stream" in hdrs.get("content-type", "")
    assert "no-cache" in hdrs.get("cache-control", "")
    events = _parse_sse_events(raw)
    assert len(events) == 1
    assert events[0].get("event") == "message"
    assert events[0].get("id") == "1"
    msg = json.loads(events[0]["data"])
    assert msg["id"] == "sse-single"
    assert msg["result"]["structuredContent"]["balance_minor"] == 910000000


def test_30_sse_batch_out_of_order_and_notification_omission(live_port: int) -> None:
    batch = [
        _balance_call("sse-slow", "acct_alpha", "usd", 110),
        {
            "jsonrpc": "2.0",
            "method": "notifications/audit",
            "params": {"event_type": "sse_batch", "tag": "s1"},
        },
        _balance_call("sse-fast", "acct_gamma", "usdc", 5),
    ]
    status, hdrs, _body, raw = _post_mcp(
        live_port,
        batch,
        headers={"Accept": "text/event-stream"},
    )
    assert status == 200
    assert "text/event-stream" in hdrs.get("content-type", "")
    events = _parse_sse_events(raw)
    assert len(events) == 2
    assert all(ev.get("event") == "message" for ev in events)
    msgs = [json.loads(ev["data"]) for ev in events]
    assert _find_by_typed_id(msgs, "sse-slow")["result"]["structuredContent"]["account_id"] == "acct_alpha"
    assert _find_by_typed_id(msgs, "sse-fast")["result"]["structuredContent"]["account_id"] == "acct_gamma"


def test_31_sse_notification_only_batch_returns_202_empty(live_port: int) -> None:
    batch = [{"jsonrpc": "2.0", "method": "notifications/initialized"}]
    status, _hdrs, _body, raw = _post_mcp(
        live_port,
        batch,
        headers={"Accept": "text/event-stream"},
    )
    assert status == 202
    assert raw == b""


# --- 7. Chunked Transfer Encoding and Multi-Tool Digest Verification ---

def test_32_chunked_transfer_encoding_batch_out_of_order(live_port: int) -> None:
    batch = [
        _balance_call("chk-1", "acct_alpha", "usd", 90),
        _balance_call("chk-2", "acct_beta", "usdc", 5),
    ]
    raw_json = json.dumps(batch).encode("utf-8")
    mid = len(raw_json) // 2
    p1, p2 = raw_json[:mid], raw_json[mid:]
    chunked_body = (
        f"{len(p1):x}\r\n".encode("ascii") + p1 + b"\r\n"
        + f"{len(p2):x}\r\n".encode("ascii") + p2 + b"\r\n"
        + b"0\r\n\r\n"
    )
    req = (
        b"POST /mcp HTTP/1.1\r\n"
        b"Host: 127.0.0.1\r\n"
        b"Content-Type: application/json\r\n"
        b"Accept: application/json\r\n"
        b"Transfer-Encoding: chunked\r\n"
        b"Connection: close\r\n\r\n"
        + chunked_body
    )
    with socket.create_connection(("127.0.0.1", live_port), timeout=5.0) as sock:
        sock.sendall(req)
        chunks: list[bytes] = []
        while True:
            buf = sock.recv(4096)
            if not buf:
                break
            chunks.append(buf)
    resp_raw = b"".join(chunks)
    head, body_bytes = resp_raw.split(b"\r\n\r\n", 1)
    assert head.startswith(b"HTTP/1.1 200")
    parsed = json.loads(body_bytes.decode("utf-8"))
    assert _find_by_typed_id(parsed, "chk-1")["result"]["structuredContent"]["account_id"] == "acct_alpha"
    assert _find_by_typed_id(parsed, "chk-2")["result"]["structuredContent"]["account_id"] == "acct_beta"


def test_33_multi_tool_batch_quote_and_receipt_hash(live_port: int) -> None:
    receipt_payload = {"merchant": "samedaydesk", "sequence": 7}
    expected_canonical = json.dumps(
        {"receipt_id": "rcpt_7", "payload": receipt_payload},
        sort_keys=True,
        separators=(",", ":"),
    )
    expected_sha = hashlib.sha256(expected_canonical.encode("utf-8")).hexdigest()

    batch = [
        {
            "jsonrpc": "2.0",
            "id": "quote-slow",
            "method": "tools/call",
            "params": {
                "name": "compute_quote",
                "arguments": {"amount_minor": 10000, "rail": "usd", "delay_ms": 95},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": "hash-fast",
            "method": "tools/call",
            "params": {
                "name": "verify_receipt_hash",
                "arguments": {"receipt_id": "rcpt_7", "payload": receipt_payload, "delay_ms": 5},
            },
        },
    ]
    status, _hdrs, body, _raw = _post_mcp(live_port, batch)
    assert status == 200
    q = _find_by_typed_id(body, "quote-slow")["result"]["structuredContent"]
    h = _find_by_typed_id(body, "hash-fast")["result"]["structuredContent"]
    assert q["fee_minor"] == 290 and q["net_minor"] == 9710
    assert h["sha256"] == expected_sha and h["verified"] is True


# --- 8. Metrics and X-Pilot-QA: 1 Exclusion ---

def test_34_metrics_excludes_x_pilot_qa_1_and_counts_external(live_port: int) -> None:
    # Send QA requests with various header casings and whitespace
    _post_mcp(live_port, _balance_call(1, "acct_alpha", "usd", 0), headers={"X-Pilot-QA": "1"})
    _post_mcp(live_port, [_balance_call(2, "acct_beta", "usdc", 0)], headers={"x-pilot-qa": "1"})
    _post_mcp(
        live_port,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"X-PILOT-QA": " 1 "},
    )
    _post_mcp(live_port, [], headers={"X-Pilot-QA": "1"})
    _post_mcp(
        live_port,
        {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        headers={"X-Pilot-QA": "1", "Accept": "text/event-stream"},
    )

    status, _hdrs, raw = _http_request(live_port, "GET", "/api/metrics")
    assert status == 200
    snap = json.loads(raw.decode("utf-8"))
    assert snap == {
        "total_requests": 0,
        "batch_requests": 0,
        "single_requests": 0,
        "tool_calls": 0,
        "error_responses": 0,
        "notifications_processed": 0,
        "sse_responses": 0,
    }, f"QA requests leaked into /api/metrics: {snap}"

    # Now send external requests (including X-Pilot-QA: 0 which is NOT excluded)
    _post_mcp(live_port, _balance_call(10, "acct_alpha", "usd", 0), headers={"X-Pilot-QA": "0"})
    _post_mcp(
        live_port,
        [
            _balance_call(11, "acct_beta", "usdc", 0),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 12, "method": "unknown/m"},
        ],
        headers={"Accept": "text/event-stream"},
    )

    status, _hdrs, raw = _http_request(live_port, "GET", "/api/metrics")
    assert status == 200
    snap2 = json.loads(raw.decode("utf-8"))
    assert snap2["total_requests"] == 2
    assert snap2["single_requests"] == 1
    assert snap2["batch_requests"] == 1
    assert snap2["tool_calls"] == 2
    assert snap2["notifications_processed"] == 1
    assert snap2["error_responses"] == 1
    assert snap2["sse_responses"] == 1

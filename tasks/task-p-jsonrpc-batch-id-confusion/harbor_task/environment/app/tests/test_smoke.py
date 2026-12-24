"""Basic smoke tests that pass on the unmodified starter server."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(port: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/healthz"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError(f"Server on port {port} did not become ready")


def _post_json(port: int, payload: object) -> tuple[int, object]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/mcp",
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def test_healthz_and_initialize() -> None:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_batch_server", "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_ready(port)
        status, body = _post_json(port, {"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert status == 200
        assert body["id"] == 1
        assert body["result"]["serverInfo"]["name"] == "mcp-batch-server"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_tools_list_and_single_call() -> None:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_batch_server", "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_ready(port)
        status, listing = _post_json(port, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert status == 200
        names = {t["name"] for t in listing["result"]["tools"]}
        assert "lookup_account_balance" in names
        assert "compute_quote" in names

        status, call_resp = _post_json(
            port,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "lookup_account_balance",
                    "arguments": {"account_id": "acct_alpha", "rail": "usdc", "delay_ms": 0},
                },
            },
        )
        assert status == 200
        assert call_resp["id"] == 3
        assert call_resp["result"]["structuredContent"]["balance_minor"] == 480500000
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_same_latency_batch_smoke() -> None:
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_batch_server", "--host", "127.0.0.1", "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        _wait_ready(port)
        batch = [
            {"jsonrpc": "2.0", "id": 10, "method": "ping"},
            {"jsonrpc": "2.0", "id": 11, "method": "ping"},
        ]
        status, body = _post_json(port, batch)
        assert status == 200
        assert isinstance(body, list)
        assert len(body) == 2
        assert {item["id"] for item in body} == {10, 11}
    finally:
        proc.terminate()
        proc.wait(timeout=5)

"""Local unit smoke tests for sse_mcp_server.

These basic smoke checks pass on the unmodified starter repository.
"""

from __future__ import annotations

import http.client
import json
import threading

from sse_mcp_server.server import create_server


def _start_server():
    httpd = create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, port


def test_healthz_ok() -> None:
    httpd, port = _start_server()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/healthz")
        resp = conn.getresponse()
        body = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        assert body == {"status": "ok"}
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_initialize_and_tools_list() -> None:
    httpd, port = _start_server()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        req = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        conn.request("POST", "/mcp", body=req, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        assert data["result"]["serverInfo"]["name"] == "sse-mcp-server"

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        req2 = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        conn.request("POST", "/mcp", body=req2, headers={"Content-Type": "application/json"})
        resp2 = conn.getresponse()
        data2 = json.loads(resp2.read().decode("utf-8"))
        assert resp2.status == 200
        names = [t["name"] for t in data2["result"]["tools"]]
        assert names == ["get_record", "list_records", "upsert_record", "delete_record"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_basic_get_record_call() -> None:
    httpd, port = _start_server()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        req = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_record", "arguments": {"record_id": "doc-1"}},
            }
        )
        conn.request("POST", "/mcp", body=req, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        sc = data["result"]["structuredContent"]
        assert sc["found"] is True
        assert sc["record_id"] == "doc-1"
        assert sc["value"] == "initial-alpha"
    finally:
        httpd.shutdown()
        httpd.server_close()

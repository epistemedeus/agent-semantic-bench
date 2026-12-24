"""Basic smoke tests for the OAuth 2.1 + MCP ledger server."""

from __future__ import annotations

import http.client
import json
import threading

import pytest

from oauth_mcp.server import create_server


@pytest.fixture()
def live_server():
    httpd = create_server(host="127.0.0.1", port=0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield ("127.0.0.1", port)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _request(addr, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection(addr[0], addr[1], timeout=5)
    hdrs = dict(headers or {})
    raw = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=raw, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read().decode("utf-8")
    resp_headers = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    return resp.status, resp_headers, json.loads(data) if data else {}


def test_healthz_and_prm(live_server):
    status, _, body = _request(live_server, "GET", "/healthz")
    assert status == 200
    assert body["status"] == "ok"

    status, _, prm = _request(live_server, "GET", "/.well-known/oauth-protected-resource/mcp")
    assert status == 200
    assert prm["resource"] == "https://api.example.test/mcp"
    assert "mcp:read" in prm["scopes_supported"]


def test_unauthenticated_mcp_returns_www_authenticate(live_server):
    status, headers, _ = _request(
        live_server,
        "POST",
        "/mcp",
        body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert status == 401
    assert "www-authenticate" in headers
    assert "oauth-protected-resource" in headers["www-authenticate"]


def test_dcr_token_and_basic_mcp_flow(live_server):
    status, _, client = _request(
        live_server,
        "POST",
        "/oauth/register",
        body={
            "client_name": "Smoke Client",
            "redirect_uris": ["https://client.example.test/callback"],
            "scope": "mcp:read mcp:write",
        },
    )
    assert status == 201

    status, _, read_tok = _request(
        live_server,
        "POST",
        "/oauth/token",
        body={
            "grant_type": "client_credentials",
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "resource": "https://api.example.test/mcp",
            "scope": "mcp:read",
        },
    )
    assert status == 200
    read_hdr = {"Authorization": f"Bearer {read_tok['access_token']}"}

    status, _, write_tok = _request(
        live_server,
        "POST",
        "/oauth/token",
        body={
            "grant_type": "client_credentials",
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "resource": "https://api.example.test/mcp",
            "scope": "mcp:write",
        },
    )
    assert status == 200
    write_hdr = {"Authorization": f"Bearer {write_tok['access_token']}"}

    status, _, listed = _request(
        live_server,
        "POST",
        "/mcp",
        body={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        headers=read_hdr,
    )
    assert status == 200
    names = {t["name"] for t in listed["result"]["tools"]}
    assert {"ledger_get", "ledger_put", "ledger_delete"} <= names

    status, _, put_res = _request(
        live_server,
        "POST",
        "/mcp",
        body={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "ledger_put", "arguments": {"key": "k1", "value": "v1"}},
        },
        headers=write_hdr,
    )
    assert status == 200
    assert put_res["result"]["content"][0]["json"]["stored"] is True

    status, _, get_res = _request(
        live_server,
        "POST",
        "/mcp",
        body={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "ledger_get", "arguments": {"key": "k1"}},
        },
        headers=read_hdr,
    )
    assert status == 200
    assert get_res["result"]["content"][0]["json"]["value"] == "v1"

    status, _, denied = _request(
        live_server,
        "POST",
        "/mcp",
        body={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "ledger_put", "arguments": {"key": "k2", "value": "nope"}},
        },
        headers=read_hdr,
    )
    assert status == 403
    assert denied["error"]["code"] == -32003

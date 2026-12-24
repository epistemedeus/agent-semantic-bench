"""Local smoke tests for the happy-path OAuth 2.1 S256 flow and MCP access."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import pytest

from oauth_pkce_mcp.server import ServerConfig, create_server

RESOURCE_A = "https://mcp-a.example/mcp"
REDIRECT = "https://client.example/callback"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk-smoke-01"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def _call(url: str, data: bytes | None = None, headers: dict[str, str] | None = None, method: str = "GET"):
    opener = build_opener(_NoRedirect)
    req = Request(url, data=data, headers=headers or {}, method=method)
    try:
        resp = opener.open(req, timeout=5)
        return resp.status, dict(resp.headers), resp.read()
    except HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read()


@pytest.fixture()
def running_server():
    srv = create_server(ServerConfig(host="127.0.0.1", port=0, signing_secret="smoke-secret-123"))
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    host, port = srv.server_address[:2]
    yield f"http://{host}:{port}"
    srv.shutdown()
    srv.server_close()


def _obtain_token(base: str) -> str:
    q = urlencode({
        "response_type": "code",
        "client_id": "mcp-client-a",
        "redirect_uri": REDIRECT,
        "code_challenge": _challenge(VERIFIER),
        "code_challenge_method": "S256",
        "resource": RESOURCE_A,
        "scope": "mcp:read mcp:write",
        "state": "xyz",
    })
    status, headers, _ = _call(f"{base}/oauth/authorize?{q}")
    assert status == 302
    location = headers.get("Location") or headers.get("location")
    code = parse_qs(urlsplit(location).query)["code"][0]
    body = urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT,
        "client_id": "mcp-client-a",
        "code_verifier": VERIFIER,
        "resource": RESOURCE_A,
    }).encode("ascii")
    status, _, raw = _call(f"{base}/oauth/token", body, {"Content-Type": "application/x-www-form-urlencoded"}, "POST")
    assert status == 200
    return json.loads(raw)["access_token"]


def test_healthz_and_as_metadata(running_server: str) -> None:
    with urlopen(f"{running_server}/healthz", timeout=5) as resp:
        assert resp.status == 200
        assert json.loads(resp.read())["status"] == "ok"
    with urlopen(f"{running_server}/.well-known/oauth-authorization-server", timeout=5) as resp:
        meta = json.loads(resp.read())
        assert meta["issuer"] == "https://auth.example"
        assert "S256" in meta["code_challenge_methods_supported"]


def test_s256_flow_and_tools_list(running_server: str) -> None:
    token = _obtain_token(running_server)
    status, _, raw = _call(
        f"{running_server}/mcp/tenant-a",
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode(),
        {"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        "POST",
    )
    assert status == 200
    names = [t["name"] for t in json.loads(raw)["result"]["tools"]]
    assert "get_tenant_profile" in names


def test_unauthenticated_mcp_returns_401_with_prm(running_server: str) -> None:
    status, headers, _ = _call(
        f"{running_server}/mcp/tenant-a",
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {}}).encode(),
        {"Content-Type": "application/json"},
        "POST",
    )
    assert status == 401
    www = headers.get("WWW-Authenticate") or headers.get("www-authenticate") or ""
    assert 'resource_metadata="https://mcp-a.example/.well-known/oauth-protected-resource/mcp/tenant-a"' in www
    with urlopen(f"{running_server}/.well-known/oauth-protected-resource/mcp/tenant-a", timeout=5) as resp:
        assert json.loads(resp.read())["resource"] == RESOURCE_A

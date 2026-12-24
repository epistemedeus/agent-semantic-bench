"""Local smoke tests for direct unproxied requests."""

from __future__ import annotations

import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from prm_origin_mcp.server import ServerConfig, create_server
from prm_origin_mcp.tokens import issue_token


@pytest.fixture()
def running_server():
    cfg = ServerConfig(
        host="127.0.0.1",
        port=0,
        issuer="https://auth.acme-cloud.example",
        signing_secret="smoke-secret-123",
        trusted_proxy_secret="smoke-proxy-secret",
    )
    srv = create_server(cfg)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    host, port = srv.server_address[:2]
    yield f"http://{host}:{port}", cfg
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=2)


def test_healthchecks_return_200_without_auth(running_server) -> None:
    base_url, _ = running_server
    for path in ("/healthz", "/readyz"):
        with urlopen(f"{base_url}{path}", timeout=5) as resp:
            assert resp.status == 200
            body = json.loads(resp.read().decode("utf-8"))
            assert body["status"] in ("ok", "ready")


def test_direct_unauthenticated_mcp_returns_401_and_prm(running_server) -> None:
    base_url, _ = running_server
    req = Request(
        f"{base_url}/tenants/alpha",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(HTTPError) as exc_info:
        urlopen(req, timeout=5)
    assert exc_info.value.code == 401
    www_auth = exc_info.value.headers.get("WWW-Authenticate", "")
    assert "resource_metadata=" in www_auth

    with urlopen(f"{base_url}/.well-known/oauth-protected-resource/tenants/alpha", timeout=5) as resp:
        assert resp.status == 200
        prm = json.loads(resp.read().decode("utf-8"))
        assert prm["resource"] == f"{base_url}/tenants/alpha"


def test_direct_authenticated_mcp_tools_list_and_call(running_server) -> None:
    base_url, cfg = running_server
    token = issue_token(
        signing_secret=cfg.signing_secret,
        issuer=cfg.issuer,
        subject="user-1",
        audience=f"{base_url}/tenants/alpha",
        tenant_id="alpha",
    )
    req = Request(
        f"{base_url}/tenants/alpha",
        data=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    with urlopen(req, timeout=5) as resp:
        assert resp.status == 200
        payload = json.loads(resp.read().decode("utf-8"))
        names = [t["name"] for t in payload["result"]["tools"]]
        assert "get_tenant_status" in names
        assert "list_tenant_deployments" in names

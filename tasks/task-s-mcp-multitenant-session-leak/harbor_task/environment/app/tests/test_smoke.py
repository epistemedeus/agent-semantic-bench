"""Baseline smoke tests for single-tenant Streamable HTTP MCP operations."""

from __future__ import annotations

import asyncio
import json
import time
import urllib.request

from mcp_multitenant_sse.auth import mint_hs256_token
from mcp_multitenant_sse.config import ServerConfig, canonical_resource_uri
from mcp_multitenant_sse.server import MultiTenantMCPServer


def _http_request(
    port: int,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: dict | None = None,
) -> tuple[int, dict[str, str], bytes]:
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        resp_headers = {k.lower(): v for k, v in resp.headers.items()}
        return resp.status, resp_headers, resp.read()


def _make_token(cfg: ServerConfig, tenant_id: str, sub: str, scope: str) -> str:
    return mint_hs256_token(
        {
            "iss": cfg.issuer,
            "sub": sub,
            "tenant_id": tenant_id,
            "aud": canonical_resource_uri(cfg.public_origin, tenant_id),
            "scope": scope,
            "exp": time.time() + 600,
        },
        cfg.signing_secret,
    )


def test_healthz_endpoint() -> None:
    async def _run() -> None:
        cfg = ServerConfig(port=0, io_delay_sec=0.005)
        srv = MultiTenantMCPServer(cfg)
        port = await srv.start()
        try:
            status, _hdrs, raw = await asyncio.to_thread(_http_request, port, "GET", "/healthz")
            assert status == 200
            data = json.loads(raw.decode("utf-8"))
            assert data["status"] == "ok"
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_single_tenant_initialize_and_tools_list() -> None:
    async def _run() -> None:
        cfg = ServerConfig(port=0, io_delay_sec=0.005)
        srv = MultiTenantMCPServer(cfg)
        port = await srv.start()
        try:
            tok = _make_token(cfg, "tenant-alpha", "alice", "mcp:read mcp:write")
            hdrs = {"Authorization": f"Bearer {tok}"}
            status, resp_hdrs, raw = await asyncio.to_thread(
                _http_request,
                port,
                "POST",
                "/mcp/tenant-alpha",
                hdrs,
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            )
            assert status == 200
            sess_id = resp_hdrs["mcp-session-id"]
            assert sess_id.startswith("mcp-sess-")

            status2, _h2, raw2 = await asyncio.to_thread(
                _http_request,
                port,
                "POST",
                "/mcp/tenant-alpha",
                {**hdrs, "Mcp-Session-Id": sess_id},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            )
            assert status2 == 200
            tools = json.loads(raw2.decode("utf-8"))["result"]["tools"]
            names = {t["name"] for t in tools}
            assert {"get_vault_record", "list_vault_records", "put_vault_record", "delete_vault_record"} <= names
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_single_tenant_tool_call_and_sse_replay() -> None:
    async def _run() -> None:
        cfg = ServerConfig(port=0, io_delay_sec=0.005)
        srv = MultiTenantMCPServer(cfg)
        port = await srv.start()
        try:
            tok = _make_token(cfg, "tenant-alpha", "alice", "mcp:read mcp:write")
            hdrs = {"Authorization": f"Bearer {tok}"}
            _, resp_hdrs, _ = await asyncio.to_thread(
                _http_request,
                port,
                "POST",
                "/mcp/tenant-alpha",
                hdrs,
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            )
            sess_id = resp_hdrs["mcp-session-id"]

            s1, h1, raw1 = await asyncio.to_thread(
                _http_request,
                port,
                "POST",
                "/mcp/tenant-alpha",
                {**hdrs, "Mcp-Session-Id": sess_id},
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {"name": "get_vault_record", "arguments": {"record_id": "alpha-secret-01"}},
                },
            )
            assert s1 == 200
            ev1 = h1["x-mcp-event-id"]
            body1 = json.loads(raw1.decode("utf-8"))
            assert body1["result"]["structuredContent"]["record"]["value"] == "ALPHA-VAULT-KEY-9182"

            s2, _h2, _raw2 = await asyncio.to_thread(
                _http_request,
                port,
                "POST",
                "/mcp/tenant-alpha",
                {**hdrs, "Mcp-Session-Id": sess_id},
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {"name": "list_vault_records", "arguments": {}},
                },
            )
            assert s2 == 200

            s3, _h3, sse_raw = await asyncio.to_thread(
                _http_request,
                port,
                "GET",
                "/mcp/tenant-alpha/stream",
                {**hdrs, "Mcp-Session-Id": sess_id, "Last-Event-ID": ev1},
            )
            assert s3 == 200
            sse_text = sse_raw.decode("utf-8")
            assert "alpha-note-02" in sse_text
        finally:
            await srv.stop()

    asyncio.run(_run())

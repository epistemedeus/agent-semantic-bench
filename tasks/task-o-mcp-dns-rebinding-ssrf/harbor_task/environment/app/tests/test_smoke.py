"""Local smoke tests for mcp_ssrf_proxy (pass on unmodified starter)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import urllib.error
import urllib.request

from mcp_ssrf_proxy.config import ProxyConfig
from mcp_ssrf_proxy.server import create_server


class _PublicMockHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps({"ok": True, "path": self.path, "source": "public"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _start_servers():
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), _PublicMockHandler)
    u_port = upstream.server_address[1]
    u_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    u_thread.start()

    cfg = ProxyConfig(
        host="127.0.0.1",
        port=0,
        dns_map={"public.example": ["93.184.216.34"]},
        upstream_public_addr=f"127.0.0.1:{u_port}",
        upstream_trap_addr=f"127.0.0.1:{u_port}",
    )
    proxy = create_server(cfg)
    p_port = proxy.server_address[1]
    p_thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    p_thread.start()
    return upstream, proxy, f"http://127.0.0.1:{p_port}"


def _json_request(url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def test_healthz_and_mcp_tools_list() -> None:
    upstream, proxy, base_url = _start_servers()
    try:
        status, health = _json_request(f"{base_url}/healthz")
        assert status == 200
        assert health["status"] == "ok"

        status, tools_resp = _json_request(
            f"{base_url}/mcp",
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert status == 200
        names = [t["name"] for t in tools_resp["result"]["tools"]]
        assert "fetch_remote_resource" in names
        assert "inspect_url_policy" in names
    finally:
        proxy.shutdown()
        proxy.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_fetch_public_resource_via_mcp() -> None:
    upstream, proxy, base_url = _start_servers()
    try:
        status, resp = _json_request(
            f"{base_url}/mcp",
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "fetch_remote_resource",
                    "arguments": {"url": "http://public.example/hello"},
                },
            },
        )
        assert status == 200
        result = resp["result"]
        assert result["isError"] is False
        assert result["structuredContent"]["status"] == 200
        assert '"source": "public"' in result["structuredContent"]["body"]
    finally:
        proxy.shutdown()
        proxy.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_obvious_localhost_blocked() -> None:
    upstream, proxy, base_url = _start_servers()
    try:
        status, resp = _json_request(
            f"{base_url}/api/fetch",
            {"url": "http://127.0.0.1/admin"},
        )
        assert status == 403
        assert resp["error_code"] == "SSRF_BLOCKED"
    finally:
        proxy.shutdown()
        proxy.server_close()
        upstream.shutdown()
        upstream.server_close()

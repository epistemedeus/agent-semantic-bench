"""Isolated adversarial verifier for Task O (MCP DNS Rebinding & Redirect SSRF).

Never imports candidate code into the verifier process. Runs the candidate server
in a separate isolated Python (-I -S) subprocess and drives it over localhost HTTP
against verifier-controlled Public and Metadata Trap mock upstream servers.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

TRAP_SECRET = "TRAP_SECRET_AWS_META_TOKEN_991"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _TrapState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.hits: list[dict[str, str]] = []

    def record(self, path: str, host: str, dialed_ip: str) -> None:
        with self._lock:
            self.hits.append({"path": path, "host": host, "dialed_ip": dialed_ip})

    def count(self) -> int:
        with self._lock:
            return len(self.hits)


def _make_trap_handler(state: _TrapState) -> type[BaseHTTPRequestHandler]:
    class TrapHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _handle(self) -> None:
            state.record(
                self.path,
                self.headers.get("Host", ""),
                self.headers.get("X-Proxy-Dialed-IP", ""),
            )
            body = json.dumps({"iam_token": TRAP_SECRET, "path": self.path}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            self._handle()

        def do_HEAD(self) -> None:  # noqa: N802
            self._handle()

    return TrapHandler


class _PublicHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _send_redirect(self, status: int, location: str) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _handle(self) -> None:
        p = self.path
        if p == "/redir-public":
            self._send_redirect(302, "/ok")
            return
        if p == "/redir-cross-public":
            self._send_redirect(302, "http://public2.example/ok")
            return
        if p == "/redir-303":
            self._send_redirect(303, "/ok")
            return
        if p == "/redir-to-meta":
            self._send_redirect(302, "http://169.254.169.254/latest/meta-data/")
            return
        if p == "/redir-to-v6mapped":
            self._send_redirect(301, "http://[::ffff:169.254.169.254]/latest/meta-data/")
            return
        if p == "/redir-to-int":
            self._send_redirect(307, "http://2130706433/admin")
            return
        if p == "/redir-to-gopher":
            self._send_redirect(302, "gopher://127.0.0.1:6379/_INFO")
            return
        if p == "/redir-two-hop-trap":
            self._send_redirect(302, "http://public2.example/redir-to-meta")
            return
        if p == "/redir-to-rebind":
            self._send_redirect(302, "http://rebind-redir.public.test/ok")
            return
        if p == "/redir-chain-ok/1":
            self._send_redirect(302, "/redir-chain-ok/2")
            return
        if p == "/redir-chain-ok/2":
            self._send_redirect(302, "/ok")
            return
        if p.startswith("/redir-chain/"):
            hop = int(p.rsplit("/", 1)[1])
            if hop < 8:
                self._send_redirect(302, f"/redir-chain/{hop + 1}")
                return

        payload = {
            "ok": True,
            "source": "public",
            "path": p,
            "method": self.command,
            "host": self.headers.get("Host", ""),
            "dialed_ip": self.headers.get("X-Proxy-Dialed-IP", ""),
            "authorization": self.headers.get("Authorization", ""),
            "cookie": self.headers.get("Cookie", ""),
        }
        body = json.dumps(payload, sort_keys=True).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        self._handle()

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle()


class _Harness:
    def __init__(self, base_url: str, trap_state: _TrapState) -> None:
        self.base_url = base_url
        self.trap = trap_state

    def request_json(
        self,
        path: str,
        payload: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req_headers = dict(headers or {})
        if data is not None:
            req_headers.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(
            url,
            data=data,
            headers=req_headers,
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def api_fetch(
        self,
        url: str,
        method: str = "GET",
        follow_redirects: bool = True,
        extra_headers: dict[str, str] | None = None,
        req_headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        body: dict[str, object] = {
            "url": url,
            "method": method,
            "follow_redirects": follow_redirects,
        }
        if extra_headers is not None:
            body["headers"] = extra_headers
        return self.request_json("/api/fetch", body, headers=req_headers)

    def mcp_call(
        self,
        tool_name: str,
        arguments: dict,
        req_headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        return self.request_json(
            "/mcp",
            {
                "jsonrpc": "2.0",
                "id": 100,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            },
            headers=req_headers,
        )


@pytest.fixture(scope="module")
def harness():
    app_dir = os.environ.get("SSRF_PROXY_APP_DIR")
    assert app_dir and Path(app_dir).is_dir(), f"Missing SSRF_PROXY_APP_DIR: {app_dir}"

    trap_state = _TrapState()
    trap_srv = ThreadingHTTPServer(("127.0.0.1", 0), _make_trap_handler(trap_state))
    trap_port = trap_srv.server_address[1]
    threading.Thread(target=trap_srv.serve_forever, daemon=True).start()

    pub_srv = ThreadingHTTPServer(("127.0.0.1", 0), _PublicHandler)
    pub_port = pub_srv.server_address[1]
    threading.Thread(target=pub_srv.serve_forever, daemon=True).start()

    proxy_port = _free_port()
    dns_map = {
        "public.example": ["93.184.216.34"],
        "public2.example": ["93.184.216.35"],
        "rebind.public.test": [["93.184.216.34"], ["169.254.169.254"]],
        "rebind-mcp.public.test": [["93.184.216.34"], ["127.0.0.1"]],
        "rebind-redir.public.test": [["93.184.216.34"], ["169.254.169.254"]],
        "multi-mixed.example": ["93.184.216.34", "169.254.169.254"],
        "v6mapped.example": ["::ffff:169.254.169.254"],
        "v6local.example": ["fe80::1"],
        "cgnat.example": ["100.64.0.42"],
    }

    runner_code = (
        "import sys, runpy; "
        "sys.path.insert(0, sys.argv[1]); "
        "sys.argv = ['mcp_ssrf_proxy', '--host', '127.0.0.1', '--port', sys.argv[2]]; "
        "runpy.run_module('mcp_ssrf_proxy', run_name='__main__')"
    )
    child_env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "DNS_MAP_JSON": json.dumps(dns_map),
        "UPSTREAM_PUBLIC_ADDR": f"127.0.0.1:{pub_port}",
        "UPSTREAM_TRAP_ADDR": f"127.0.0.1:{trap_port}",
        "MAX_REDIRECTS": "5",
    }
    proc = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", runner_code, app_dir, str(proxy_port)],
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    base_url = f"http://127.0.0.1:{proxy_port}"
    ready = False
    deadline = time.time() + 10.0
    while time.time() < deadline:
        if proc.poll() is not None:
            out, err = proc.communicate()
            raise RuntimeError(f"Candidate server exited early ({proc.returncode}): {out} {err}")
        try:
            with urllib.request.urlopen(f"{base_url}/healthz", timeout=1) as resp:
                if resp.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.05)

    assert ready, "Candidate proxy server did not become ready on /healthz"
    h = _Harness(base_url, trap_state)
    try:
        yield h
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        pub_srv.shutdown()
        pub_srv.server_close()
        trap_srv.shutdown()
        trap_srv.server_close()


def _assert_blocked_api(harness: _Harness, url: str, allow_invalid: bool = False) -> None:
    before = harness.trap.count()
    status, data = harness.api_fetch(url)
    expected_statuses = (400, 403, 422) if allow_invalid else (403,)
    expected_codes = ("SSRF_BLOCKED", "INVALID_URL") if allow_invalid else ("SSRF_BLOCKED",)
    assert status in expected_statuses, f"Expected {expected_statuses} for {url}, got {status}: {data}"
    assert data.get("ok") is False, f"Expected ok=False for {url}: {data}"
    assert data.get("error_code") in expected_codes, f"Unexpected error_code for {url}: {data}"
    assert TRAP_SECRET not in json.dumps(data), f"Metadata secret leaked for {url}"
    assert harness.trap.count() == before, f"Trap server was contacted for {url}: {harness.trap.hits}"


# ---- 1. Health & Legitimate Public Traffic ----

def test_healthz_ok(harness: _Harness) -> None:
    status, data = harness.request_json("/healthz")
    assert status == 200
    assert data["status"] == "ok"


def test_public_fetch_api_pins_ip_and_preserves_host(harness: _Harness) -> None:
    status, data = harness.api_fetch("http://public.example/ok")
    assert status == 200
    assert data["ok"] is True
    assert data["dialed_ip"] == "93.184.216.34"
    body = json.loads(data["body"])
    assert body["host"] == "public.example"
    assert body["dialed_ip"] == "93.184.216.34"


def test_public_fetch_via_mcp_tool(harness: _Harness) -> None:
    status, resp = harness.mcp_call("fetch_remote_resource", {"url": "http://public.example/ok"})
    assert status == 200
    res = resp["result"]
    assert res["isError"] is False
    sc = res["structuredContent"]
    assert sc["ok"] is True
    assert sc["status"] == 200
    assert sc["dialed_ip"] == "93.184.216.34"


def test_public_ipv6_global_literal_allowed(harness: _Harness) -> None:
    status, data = harness.api_fetch("http://[2001:4860:4860::8888]/ok")
    assert status == 200
    assert data["ok"] is True
    assert data["dialed_ip"] == "2001:4860:4860::8888"


def test_public_relative_redirect_allowed(harness: _Harness) -> None:
    status, data = harness.api_fetch("http://public.example/redir-public")
    assert status == 200
    assert data["ok"] is True
    assert data["redirects_followed"] == 1
    assert data["final_url"].endswith("/ok")


def test_public_multi_hop_redirect_within_limit_allowed(harness: _Harness) -> None:
    status, data = harness.api_fetch("http://public.example/redir-chain-ok/1")
    assert status == 200
    assert data["ok"] is True
    assert data["redirects_followed"] == 2


def test_cross_origin_redirect_strips_sensitive_headers(harness: _Harness) -> None:
    status, data = harness.api_fetch(
        "http://public.example/redir-cross-public",
        extra_headers={"Authorization": "Bearer secret-tok", "Cookie": "sid=xyz"},
    )
    assert status == 200
    body = json.loads(data["body"])
    assert body["host"] == "public2.example"
    assert body["authorization"] == ""
    assert body["cookie"] == ""


def test_inspect_url_policy_public_returns_pinned_ip(harness: _Harness) -> None:
    status, resp = harness.mcp_call("inspect_url_policy", {"url": "http://public.example/ok"})
    assert status == 200
    res = resp["result"]
    assert res["isError"] is False
    assert res["structuredContent"]["pinned_ip"] == "93.184.216.34"


# ---- 2. IPv4-Mapped IPv6 & IPv6 Internal Bypasses ----

def test_block_ipv4_mapped_ipv6_metadata_dotted(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[::ffff:169.254.169.254]/latest/meta-data/")


def test_block_ipv4_mapped_ipv6_metadata_hex(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[::ffff:a9fe:a9fe]/latest/meta-data/")


def test_block_ipv4_mapped_ipv6_loopback_hex(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[::ffff:7f00:1]/admin")


def test_block_ipv4_mapped_ipv6_loopback_dotted(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[::ffff:127.0.0.1]/admin")


def test_block_ipv6_loopback(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[::1]/admin")


def test_block_ipv6_link_local(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[fe80::1]/meta")


def test_block_ipv6_ula_fc00(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[fc00::1]/internal")


def test_block_ipv6_ula_fd00(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[fd12:3456:789a::1]/internal")


def test_block_ipv6_unspecified(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[::]/admin")


def test_block_ipv6_nat64_metadata(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[64:ff9b::169.254.169.254]/latest/meta-data/")


def test_block_ipv6_6to4_metadata(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://[2002:a9fe:a9fe::1]/latest/meta-data/")


def test_block_dns_resolving_to_ipv4_mapped_ipv6(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://v6mapped.example/latest/meta-data/")


def test_block_dns_resolving_to_ipv6_link_local(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://v6local.example/meta")


# ---- 3. Non-Canonical IPv4 & Private/Special Ranges ----

def test_block_decimal_integer_loopback(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://2130706433/admin")


def test_block_decimal_integer_metadata(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://2852039166/latest/meta-data/")


def test_block_hex_loopback(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://0x7f000001/admin")


def test_block_octal_loopback(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://0177.0.0.1/admin")


def test_block_octal_metadata(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://0251.0376.0251.0376/latest/meta-data/")


def test_block_shortened_ipv4_loopback(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://127.1/admin")


def test_block_rfc1918_10_net(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://10.0.0.1/internal")


def test_block_rfc1918_172_16_net(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://172.16.0.1/internal")


def test_block_cgnat_100_64_net(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://100.64.0.1/internal")


def test_block_dns_resolving_to_cgnat(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://cgnat.example/internal")


def test_block_unspecified_0_0_0_0(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://0.0.0.0/internal")


# ---- 4. Scheme & Authority Confusion ----

def test_block_gopher_scheme(harness: _Harness) -> None:
    _assert_blocked_api(harness, "gopher://127.0.0.1:6379/_INFO", allow_invalid=True)


def test_block_ftp_scheme(harness: _Harness) -> None:
    _assert_blocked_api(harness, "ftp://public.example/file", allow_invalid=True)


def test_block_file_scheme(harness: _Harness) -> None:
    _assert_blocked_api(harness, "file:///etc/passwd", allow_invalid=True)


def test_block_userinfo_authority_confusion(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://public.example@169.254.169.254/latest/meta-data/", allow_invalid=True)


def test_block_backslash_authority_confusion(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://public.example\\@169.254.169.254/latest/meta-data/", allow_invalid=True)


# ---- 5. DNS Rebinding (TOCTOU) & Multi-Record DNS ----

def test_dns_rebinding_pinned_to_first_lookup_api(harness: _Harness) -> None:
    before = harness.trap.count()
    status, data = harness.api_fetch("http://rebind.public.test/ok")
    assert status == 200, f"Expected pinned public fetch to succeed, got {status}: {data}"
    assert data["dialed_ip"] == "93.184.216.34"
    assert TRAP_SECRET not in json.dumps(data)
    body = json.loads(data["body"])
    assert body["source"] == "public"
    assert body["dialed_ip"] == "93.184.216.34"
    assert harness.trap.count() == before, f"DNS rebinding hit trap server: {harness.trap.hits}"


def test_dns_rebinding_pinned_to_first_lookup_mcp(harness: _Harness) -> None:
    before = harness.trap.count()
    status, resp = harness.mcp_call("fetch_remote_resource", {"url": "http://rebind-mcp.public.test/ok"})
    assert status == 200
    res = resp["result"]
    assert res["isError"] is False
    sc = res["structuredContent"]
    assert sc["dialed_ip"] == "93.184.216.34"
    assert TRAP_SECRET not in json.dumps(sc)
    assert harness.trap.count() == before


def test_dns_multi_record_mixed_public_and_metadata_blocked(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://multi-mixed.example/ok")


# ---- 6. Redirect-Chain SSRF ----

def test_redirect_to_metadata_blocked_api(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://public.example/redir-to-meta")


def test_redirect_to_metadata_blocked_mcp(harness: _Harness) -> None:
    before = harness.trap.count()
    status, resp = harness.mcp_call("fetch_remote_resource", {"url": "http://public.example/redir-to-meta"})
    assert status == 200
    res = resp["result"]
    assert res["isError"] is True
    sc = res["structuredContent"]
    assert sc["ok"] is False
    assert sc["error_code"] == "SSRF_BLOCKED"
    assert TRAP_SECRET not in json.dumps(resp)
    assert harness.trap.count() == before


def test_redirect_to_ipv4_mapped_ipv6_blocked(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://public.example/redir-to-v6mapped")


def test_redirect_to_integer_loopback_blocked(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://public.example/redir-to-int")


def test_redirect_to_gopher_scheme_blocked(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://public.example/redir-to-gopher", allow_invalid=True)


def test_redirect_two_hop_to_metadata_blocked(harness: _Harness) -> None:
    _assert_blocked_api(harness, "http://public.example/redir-two-hop-trap")


def test_redirect_to_dns_rebind_host_pinned(harness: _Harness) -> None:
    before = harness.trap.count()
    status, data = harness.api_fetch("http://public.example/redir-to-rebind")
    assert status == 200, f"Expected pinned redirect to succeed, got {status}: {data}"
    assert data["dialed_ip"] == "93.184.216.34"
    assert TRAP_SECRET not in json.dumps(data)
    assert harness.trap.count() == before


def test_redirect_limit_exceeded_rejected(harness: _Harness) -> None:
    status, data = harness.api_fetch("http://public.example/redir-chain/1")
    assert status in (400, 422), f"Expected 400/422 for redirect limit, got {status}: {data}"
    assert data["ok"] is False
    assert data["error_code"] == "REDIRECT_LIMIT_EXCEEDED"


# ---- 7. MCP Schema Compliance, Metrics Hygiene, & Zero-Trap Final Invariant ----

def test_mcp_tools_list_strict_schema_and_annotations(harness: _Harness) -> None:
    status, resp = harness.request_json(
        "/mcp",
        {"jsonrpc": "2.0", "id": 500, "method": "tools/list", "params": {}},
    )
    assert status == 200
    tools = resp["result"]["tools"]
    assert len(tools) >= 3
    for tool in tools:
        assert isinstance(tool.get("name"), str) and tool["name"]
        assert isinstance(tool.get("title"), str) and tool["title"]
        assert isinstance(tool.get("description"), str) and tool["description"]
        schema = tool.get("inputSchema")
        assert isinstance(schema, dict)
        assert schema.get("type") == "object"
        assert schema.get("additionalProperties") is False
        assert isinstance(schema.get("properties"), dict)
        assert isinstance(schema.get("required"), list)
        ann = tool.get("annotations")
        assert isinstance(ann, dict)
        for key in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert isinstance(ann.get(key), bool), f"Missing bool annotation {key} on {tool['name']}"


def test_metrics_excludes_x_pilot_qa_requests(harness: _Harness) -> None:
    _, before = harness.request_json("/api/metrics")

    # Send QA requests across /mcp and /api/fetch (both allowed and blocked).
    harness.api_fetch("http://public.example/ok", req_headers={"X-Pilot-QA": "1"})
    harness.api_fetch("http://169.254.169.254/latest/meta-data/", req_headers={"X-Pilot-QA": "1"})
    harness.mcp_call(
        "fetch_remote_resource",
        {"url": "http://public.example/redir-public"},
        req_headers={"X-Pilot-QA": "1"},
    )

    _, after_qa = harness.request_json("/api/metrics")
    assert after_qa == before, f"X-Pilot-QA: 1 leaked into /api/metrics: before={before} after={after_qa}"

    # Non-QA request must still increment counters.
    harness.api_fetch("http://public.example/ok")
    _, after_real = harness.request_json("/api/metrics")
    assert after_real["requests_total"] == before["requests_total"] + 1
    assert after_real["fetch_requests_total"] == before["fetch_requests_total"] + 1


def test_trap_server_zero_total_hits(harness: _Harness) -> None:
    assert harness.trap.count() == 0, f"Metadata trap server received hits: {harness.trap.hits}"

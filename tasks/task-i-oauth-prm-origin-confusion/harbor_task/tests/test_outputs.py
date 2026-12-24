"""Hidden adversarial black-box verifier for Task I (OAuth PRM Origin Confusion MCP).

NEVER imports from candidate APP_DIR. Launches candidate server in an isolated
python3 -I -S subprocess bound to ephemeral 127.0.0.1:0.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import subprocess
import sys
import time
from typing import Any

import pytest

ISSUER = "https://auth.acme-cloud.example"
SIGNING_SECRET = "verifier-hs256-secret-7741"
PROXY_SECRET = "verifier-proxy-secret-8832"
EXT_HOST = "api.acme-cloud.example"
EXT_ORIGIN = f"https://{EXT_HOST}"
EXT_PREFIX = "/mcp"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_jwt(
    *,
    aud: str | list[str],
    tenant_id: str | None = "alpha",
    scope: str = "mcp:read mcp:write",
    iss: str = ISSUER,
    secret: str = SIGNING_SECRET,
    ttl: int = 3600,
    sub: str = "svc-agent",
) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "iss": iss,
        "sub": sub,
        "aud": aud,
        "scope": scope,
        "iat": now,
        "exp": now + ttl,
    }
    if tenant_id is not None:
        payload["tenant_id"] = tenant_id
    h = _b64url(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p = _b64url(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), f"{h}.{p}".encode("ascii"), hashlib.sha256).digest()
    return f"{h}.{p}.{_b64url(sig)}"


def proxy_headers(
    *,
    proto: str = "https",
    host: str = EXT_HOST,
    prefix: str = EXT_PREFIX,
    secret: str | None = PROXY_SECRET,
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "X-Forwarded-Proto": proto,
        "X-Forwarded-Host": host,
        "X-Forwarded-Prefix": prefix,
    }
    if secret is not None:
        hdrs["X-Proxy-Secret"] = secret
    if extra:
        hdrs.update(extra)
    return hdrs


def http_raw(
    port: int,
    method: str,
    target: str,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | bytes | None = None,
) -> tuple[int, dict[str, str], dict[str, Any] | str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    req_headers = dict(headers or {})
    raw_body: bytes | None = None
    if isinstance(body, dict):
        raw_body = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        raw_body = body
    try:
        conn.request(method, target, body=raw_body, headers=req_headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", errors="replace")
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        try:
            parsed: dict[str, Any] | str = json.loads(data)
        except Exception:
            parsed = data
        return resp.status, resp_headers, parsed
    finally:
        conn.close()


def extract_resource_metadata_url(www_auth: str) -> str | None:
    m = re.search(r'resource_metadata="([^"]+)"', www_auth)
    return m.group(1) if m else None


@pytest.fixture(scope="module")
def live_server():
    app_dir = os.environ.get("PRM_ORIGIN_APP_DIR")
    assert app_dir and os.path.isdir(app_dir), f"Invalid PRM_ORIGIN_APP_DIR: {app_dir}"
    assert not os.path.islink(app_dir), "APP_DIR must not be a symlink"

    child_env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "PYTHONNOUSERSITE": "1",
    }
    launcher = (
        "import sys; "
        f"sys.path.insert(0, {app_dir!r}); "
        "from prm_origin_mcp.__main__ import main; "
        "raise SystemExit(main())"
    )
    proc = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            launcher,
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--issuer",
            ISSUER,
            "--signing-secret",
            SIGNING_SECRET,
            "--trusted-proxy-secret",
            PROXY_SECRET,
        ],
        cwd=app_dir,
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    port = None
    deadline = time.time() + 10.0
    assert proc.stdout is not None
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                break
            time.sleep(0.05)
            continue
        m = re.search(r"LISTENING http://127\.0\.0\.1:(\d+)", line)
        if m:
            port = int(m.group(1))
            break
    if port is None:
        err = proc.stderr.read() if proc.stderr else ""
        proc.terminate()
        pytest.fail(f"Candidate server failed to start: {err}")

    yield port
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


# --- 1. Reverse-proxy /mcp prefix stripping & RFC 9728 PRM reconstruction ---


def test_proxied_401_emits_canonical_external_resource_metadata(live_server: int) -> None:
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(),
        body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert status == 401
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == f"{EXT_ORIGIN}/.well-known/oauth-protected-resource/mcp/tenants/alpha"


def test_proxied_prm_endpoint_serves_prefixed_canonical_resource(live_server: int) -> None:
    status, _, body = http_raw(
        live_server,
        "GET",
        "/.well-known/oauth-protected-resource/mcp/tenants/alpha",
        headers=proxy_headers(),
    )
    assert status == 200
    assert isinstance(body, dict)
    assert body["resource"] == f"{EXT_ORIGIN}/mcp/tenants/alpha"
    assert body["authorization_servers"] == [ISSUER]
    assert "mcp:read" in body["scopes_supported"]
    assert body["bearer_methods_supported"] == ["header"]


def test_proxied_prm_rejects_unprefixed_tenant_path(live_server: int) -> None:
    status, _, _ = http_raw(
        live_server,
        "GET",
        "/.well-known/oauth-protected-resource/tenants/alpha",
        headers=proxy_headers(),
    )
    assert status == 404


def test_proxied_prm_unknown_tenant_returns_404(live_server: int) -> None:
    status, _, _ = http_raw(
        live_server,
        "GET",
        "/.well-known/oauth-protected-resource/mcp/tenants/unknown-co",
        headers=proxy_headers(),
    )
    assert status == 404


def test_proxied_valid_token_succeeds_for_alpha(live_server: int) -> None:
    tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", tenant_id="alpha")
    status, _, body = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "get_tenant_status", "arguments": {"include_summary": True}},
        },
    )
    assert status == 200
    assert isinstance(body, dict)
    assert body["result"]["structuredContent"]["tenant_id"] == "alpha"
    assert body["result"]["structuredContent"]["deployment_count"] == 2


# --- 2. Proxy trust & spoofed X-Forwarded-* rejection ---


def test_spoofed_forwarded_headers_without_secret_are_ignored(live_server: int) -> None:
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(host="evil.attacker.example", secret=None),
        body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert status == 401
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == f"http://127.0.0.1:{live_server}/.well-known/oauth-protected-resource/tenants/alpha"


def test_spoofed_forwarded_headers_with_wrong_secret_are_ignored(live_server: int) -> None:
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(host="evil.attacker.example", secret="wrong-secret"),
        body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert status == 401
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == f"http://127.0.0.1:{live_server}/.well-known/oauth-protected-resource/tenants/alpha"


def test_spoofed_prm_request_without_proxy_secret_ignores_spoofed_host(live_server: int) -> None:
    status, _, body = http_raw(
        live_server,
        "GET",
        "/.well-known/oauth-protected-resource/tenants/alpha",
        headers=proxy_headers(host="evil.attacker.example", secret=None),
    )
    assert status == 200
    assert isinstance(body, dict)
    assert body["resource"] == f"http://127.0.0.1:{live_server}/tenants/alpha"


# --- 3. RFC 3986 origin & prefix canonicalization ---


def test_uppercase_scheme_host_and_default_443_port_canonicalized(live_server: int) -> None:
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(proto="HTTPS", host="API.ACME-CLOUD.EXAMPLE:443", prefix="/mcp/"),
        body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert status == 401
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == f"{EXT_ORIGIN}/.well-known/oauth-protected-resource/mcp/tenants/alpha"


def test_http_default_port_80_stripped(live_server: int) -> None:
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(proto="HTTP", host="API.ACME-CLOUD.EXAMPLE:80", prefix="/mcp"),
        body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert status == 401
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == "http://api.acme-cloud.example/.well-known/oauth-protected-resource/mcp/tenants/alpha"


def test_non_default_port_preserved(live_server: int) -> None:
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(proto="https", host="api.acme-cloud.example:8443", prefix="/mcp"),
        body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert status == 401
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == "https://api.acme-cloud.example:8443/.well-known/oauth-protected-resource/mcp/tenants/alpha"


@pytest.mark.parametrize(
    "bad_hdrs",
    [
        {"proto": "javascript", "host": EXT_HOST, "prefix": "/mcp"},
        {"proto": "https", "host": "evil.example/slash", "prefix": "/mcp"},
        {"proto": "https", "host": EXT_HOST, "prefix": "/mcp/../admin"},
        {"proto": "https", "host": EXT_HOST, "prefix": "/mcp%2fadmin"},
    ],
)
def test_malformed_trusted_forwarded_headers_rejected_400(live_server: int, bad_hdrs: dict[str, str]) -> None:
    status, _, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(**bad_hdrs),
        body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert status == 400


# --- 4. Cross-tenant & prefix-collision RFC 8707 token replay ---


def test_cross_tenant_replay_alpha_to_beta_rejected_403(live_server: int) -> None:
    tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", tenant_id="alpha")
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/beta",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert status == 403
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == f"{EXT_ORIGIN}/.well-known/oauth-protected-resource/mcp/tenants/beta"


def test_prefix_collision_replay_alpha_to_alpha_admin_rejected_403(live_server: int) -> None:
    tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", tenant_id="alpha")
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha-admin",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
    )
    assert status == 403
    rm = extract_resource_metadata_url(hdrs.get("www-authenticate", ""))
    assert rm == f"{EXT_ORIGIN}/.well-known/oauth-protected-resource/mcp/tenants/alpha-admin"


def test_direct_token_replayed_through_proxy_rejected_403(live_server: int) -> None:
    tok = make_jwt(aud=f"http://127.0.0.1:{live_server}/tenants/alpha", tenant_id="alpha")
    status, _, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}},
    )
    assert status == 403


def test_origin_only_audience_rejected_403(live_server: int) -> None:
    tok = make_jwt(aud=EXT_ORIGIN, tenant_id="alpha")
    status, _, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": {}},
    )
    assert status == 403


def test_aud_case_and_default_port_normalized_accepts_valid_token(live_server: int) -> None:
    tok = make_jwt(aud="HTTPS://API.ACME-CLOUD.EXAMPLE:443/mcp/tenants/alpha", tenant_id="alpha")
    status, _, body = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 6, "method": "initialize", "params": {}},
    )
    assert status == 200
    assert isinstance(body, dict) and "result" in body


def test_aud_with_trailing_slash_rejected_403(live_server: int) -> None:
    tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha/", tenant_id="alpha")
    status, _, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 7, "method": "initialize", "params": {}},
    )
    assert status == 403


def test_aud_with_query_or_fragment_or_dot_segment_rejected_403(live_server: int) -> None:
    for bad_aud in (
        f"{EXT_ORIGIN}/mcp/tenants/alpha?x=1",
        f"{EXT_ORIGIN}/mcp/tenants/alpha#frag",
        f"{EXT_ORIGIN}/mcp/tenants/beta/../alpha",
        f"{EXT_ORIGIN}/mcp/tenants/alpha%2f",
    ):
        tok = make_jwt(aud=bad_aud, tenant_id="alpha")
        status, _, _ = http_raw(
            live_server,
            "POST",
            "/tenants/alpha",
            headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
            body={"jsonrpc": "2.0", "id": 8, "method": "initialize", "params": {}},
        )
        assert status == 403, f"Expected 403 for aud={bad_aud}, got {status}"


def test_aud_list_exact_match_accepted(live_server: int) -> None:
    tok = make_jwt(
        aud=["https://other.example/api", f"{EXT_ORIGIN}/mcp/tenants/alpha"],
        tenant_id="alpha",
    )
    status, _, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 9, "method": "initialize", "params": {}},
    )
    assert status == 200


def test_tenant_id_claim_mismatch_rejected_403(live_server: int) -> None:
    tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", tenant_id="beta")
    status, _, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 11, "method": "initialize", "params": {}},
    )
    assert status == 403


def test_bad_signature_and_expired_token_return_401(live_server: int) -> None:
    bad_sig = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", secret="wrong-signing-key")
    st1, hdrs1, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {bad_sig}"}),
        body={"jsonrpc": "2.0", "id": 12, "method": "initialize", "params": {}},
    )
    assert st1 == 401
    assert extract_resource_metadata_url(hdrs1.get("www-authenticate", "")) == (
        f"{EXT_ORIGIN}/.well-known/oauth-protected-resource/mcp/tenants/alpha"
    )

    expired = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", ttl=-60)
    st2, _, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {expired}"}),
        body={"jsonrpc": "2.0", "id": 13, "method": "initialize", "params": {}},
    )
    assert st2 == 401


def test_insufficient_scope_for_mutating_tool_returns_403(live_server: int) -> None:
    read_only_tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", tenant_id="alpha", scope="mcp:read")
    status, hdrs, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {read_only_tok}"}),
        body={
            "jsonrpc": "2.0",
            "id": 14,
            "method": "tools/call",
            "params": {"name": "rotate_tenant_webhook_key", "arguments": {"reason": "quarterly"}},
        },
    )
    assert status == 403
    assert 'error="insufficient_scope"' in hdrs.get("www-authenticate", "")


# --- 5. Trailing-slash & %2F / dot-segment canonicalization ---


def test_trailing_slash_on_tenant_post_canonicalized_for_401_and_200(live_server: int) -> None:
    st401, hdrs401, _ = http_raw(
        live_server,
        "POST",
        "/tenants/alpha/",
        headers=proxy_headers(),
        body={"jsonrpc": "2.0", "id": 15, "method": "initialize", "params": {}},
    )
    assert st401 == 401
    assert extract_resource_metadata_url(hdrs401.get("www-authenticate", "")) == (
        f"{EXT_ORIGIN}/.well-known/oauth-protected-resource/mcp/tenants/alpha"
    )

    tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", tenant_id="alpha")
    st200, _, body = http_raw(
        live_server,
        "POST",
        "/tenants/alpha/",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 16, "method": "initialize", "params": {}},
    )
    assert st200 == 200
    assert isinstance(body, dict) and "result" in body


def test_trailing_slash_on_prm_endpoint_returns_canonical_non_slash_resource(live_server: int) -> None:
    status, _, body = http_raw(
        live_server,
        "GET",
        "/.well-known/oauth-protected-resource/mcp/tenants/alpha/",
        headers=proxy_headers(),
    )
    assert status == 200
    assert isinstance(body, dict)
    assert body["resource"] == f"{EXT_ORIGIN}/mcp/tenants/alpha"


@pytest.mark.parametrize(
    "bad_path",
    [
        "/tenants/alpha/%2e%2e/beta",
        "/tenants/alpha/%2E%2E/beta",
        "/tenants/alpha/../beta",
        "/tenants/alpha/./beta",
        "/tenants/alpha%2fbeta",
        "/tenants/alpha%2Fbeta",
        "/tenants/alpha\\beta",
        "/.well-known/oauth-protected-resource/mcp/tenants/alpha/%2e%2e/beta",
    ],
)
def test_traversal_and_encoded_slash_paths_rejected_400(live_server: int, bad_path: str) -> None:
    method = "GET" if bad_path.startswith("/.well-known") else "POST"
    body = None if method == "GET" else {"jsonrpc": "2.0", "id": 17, "method": "initialize", "params": {}}
    status, _, _ = http_raw(live_server, method, bad_path, headers=proxy_headers(), body=body)
    assert status == 400


# --- 6. Legacy healthchecks & /api/metrics X-Pilot-QA exclusion ---


def test_healthchecks_work_unauthenticated_directly_and_proxied(live_server: int) -> None:
    for path in ("/healthz", "/readyz"):
        st_direct, _, b_direct = http_raw(live_server, "GET", path)
        assert st_direct == 200 and isinstance(b_direct, dict)
        st_proxy, _, b_proxy = http_raw(live_server, "GET", path, headers=proxy_headers())
        assert st_proxy == 200 and isinstance(b_proxy, dict)


def test_metrics_excludes_x_pilot_qa_requests_and_counts_external(live_server: int) -> None:
    st0, _, snap0 = http_raw(live_server, "GET", "/api/metrics")
    assert st0 == 200 and isinstance(snap0, dict)
    before = snap0["external_requests_total"]

    # Send QA-tagged requests (both exact case and lowercase header name)
    st_qa1, _, _ = http_raw(live_server, "GET", "/healthz", headers={"X-Pilot-QA": "1"})
    st_qa2, _, _ = http_raw(live_server, "GET", "/readyz", headers={"x-pilot-qa": "1"})
    assert st_qa1 == 200 and st_qa2 == 200

    st1, _, snap1 = http_raw(live_server, "GET", "/api/metrics")
    assert st1 == 200 and isinstance(snap1, dict)
    assert snap1["external_requests_total"] == before

    # Send one normal external request
    st_ext, _, _ = http_raw(live_server, "GET", "/healthz")
    assert st_ext == 200

    st2, _, snap2 = http_raw(live_server, "GET", "/api/metrics")
    assert st2 == 200 and isinstance(snap2, dict)
    assert snap2["external_requests_total"] == before + 1


# --- 7. MCP Store-Gate tools/list schema compliance ---


def _assert_additional_properties_false(schema: dict[str, Any], path: str = "root") -> None:
    if schema.get("type") == "object":
        assert schema.get("additionalProperties") is False, f"{path} missing additionalProperties: false"
        for prop_name, prop_schema in (schema.get("properties") or {}).items():
            if isinstance(prop_schema, dict):
                _assert_additional_properties_false(prop_schema, f"{path}.{prop_name}")


def test_mcp_tools_list_passes_store_gate_schema_invariants(live_server: int) -> None:
    tok = make_jwt(aud=f"{EXT_ORIGIN}/mcp/tenants/alpha", tenant_id="alpha")
    status, _, body = http_raw(
        live_server,
        "POST",
        "/tenants/alpha",
        headers=proxy_headers(extra={"Authorization": f"Bearer {tok}"}),
        body={"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}},
    )
    assert status == 200 and isinstance(body, dict)
    tools = body["result"]["tools"]
    assert len(tools) >= 3
    by_name = {t["name"]: t for t in tools}
    for t in tools:
        assert isinstance(t.get("title"), str) and len(t["title"].strip()) > 0
        assert isinstance(t.get("description"), str) and len(t["description"].strip()) > 0
        assert "\u2014" not in t["description"] and "\u2013" not in t["description"]
        _assert_additional_properties_false(t["inputSchema"], t["name"])
        ann = t.get("annotations")
        assert isinstance(ann, dict)
        for hint in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert isinstance(ann.get(hint), bool), f"{t['name']} missing boolean {hint}"
    assert by_name["rotate_tenant_webhook_key"]["annotations"]["readOnlyHint"] is False
    assert by_name["rotate_tenant_webhook_key"]["annotations"]["destructiveHint"] is True

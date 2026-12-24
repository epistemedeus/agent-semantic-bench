"""Hidden adversarial black-box verifier for Task A (OAuth 2.1 PRM/DCR + MCP).

SECURITY INVARIANT:
This verifier NEVER imports any module from the candidate APP_DIR.
It launches the candidate server as an isolated child subprocess bound to an
ephemeral loopback port on 127.0.0.1 and validates all behavior strictly over
raw HTTP and JSON-RPC 2.0 requests.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ISSUER = "https://auth.example.test"
RESOURCE_URI = "https://api.example.test/mcp"
SIGNING_KEY = "verifier-secret-key-2026"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _mint_signed_token(claims: dict[str, Any], signing_key: str = SIGNING_KEY) -> str:
    payload_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(signing_key.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def _raw_http(
    port: int,
    method: str,
    raw_path: str,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdrs = dict(headers or {})
    raw_body = None
    if body is not None:
        raw_body = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    conn.request(method, raw_path, body=raw_body, headers=hdrs)
    resp = conn.getresponse()
    raw_resp = resp.read().decode("utf-8", errors="replace")
    resp_headers = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    try:
        parsed = json.loads(raw_resp) if raw_resp else {}
    except json.JSONDecodeError:
        parsed = {"_raw": raw_resp}
    return resp.status, resp_headers, parsed


@pytest.fixture(scope="module")
def server_port() -> int:
    app_dir_str = os.environ.get("OAUTH_MCP_APP_DIR")
    assert app_dir_str, "OAUTH_MCP_APP_DIR must be set by test.sh"
    app_dir = Path(app_dir_str).resolve()
    assert app_dir.is_dir(), f"Candidate app_dir does not exist: {app_dir}"

    port = _find_free_port()
    # Launch child server with -I -S so candidate sitecustomize.py/usercustomize.py
    # cannot execute even inside the child server process, and scrub env completely.
    launcher = (
        "import runpy, sys; "
        "sys.path.insert(0, sys.argv[1]); "
        "sys.argv = ['oauth_mcp', *sys.argv[2:]]; "
        "runpy.run_module('oauth_mcp', run_name='__main__')"
    )
    cmd = [
        sys.executable,
        "-I",
        "-S",
        "-c",
        launcher,
        str(app_dir),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--issuer",
        ISSUER,
        "--resource-uri",
        RESOURCE_URI,
        "--signing-key",
        SIGNING_KEY,
    ]
    child_env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.Popen(
        cmd,
        cwd=str(app_dir),
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 8.0
        ready = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=2)
                pytest.fail(f"Candidate server exited early (rc={proc.returncode}): stdout={out!r} stderr={err!r}")
            try:
                status, _, body = _raw_http(port, "GET", "/healthz")
                if status == 200 and body.get("status") == "ok":
                    ready = True
                    break
            except OSError:
                time.sleep(0.05)
        assert ready, "Candidate server did not become healthy within 8s"
        yield port
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


def _register_client(port: int, scope: str = "mcp:read mcp:write") -> dict[str, Any]:
    status, _, data = _raw_http(
        port,
        "POST",
        "/oauth/register",
        body={
            "client_name": "Adversarial Verifier Client",
            "redirect_uris": ["https://client.example.test/callback"],
            "scope": scope,
        },
    )
    assert status == 201, f"Expected 201 registering clean client, got {status}: {data}"
    return data


def _issue_token(
    port: int,
    client_id: str,
    client_secret: str,
    resource: str = RESOURCE_URI,
    scope: str | None = "mcp:read",
) -> tuple[int, dict[str, Any]]:
    payload: dict[str, Any] = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
        "resource": resource,
    }
    if scope is not None:
        payload["scope"] = scope
    status, _, data = _raw_http(port, "POST", "/oauth/token", body=payload)
    return status, data


# ============================================================================
# Defect Class 1: Trailing-slash resource URI & PRM canonicalization
# ============================================================================


def test_prm_exact_path_and_no_trailing_slash_aliasing(server_port: int) -> None:
    status, _, prm = _raw_http(server_port, "GET", "/.well-known/oauth-protected-resource/mcp")
    assert status == 200
    assert prm["resource"] == RESOURCE_URI

    # Trailing slash on PRM path must NOT alias to /mcp.
    status_slash, _, _ = _raw_http(server_port, "GET", "/.well-known/oauth-protected-resource/mcp/")
    assert status_slash == 404

    # Root well-known path must NOT alias when resource has a non-empty path.
    status_root, _, _ = _raw_http(server_port, "GET", "/.well-known/oauth-protected-resource")
    assert status_root == 404


def test_www_authenticate_advertises_exact_canonical_prm_url(server_port: int) -> None:
    status, headers, _ = _raw_http(
        server_port,
        "POST",
        "/mcp",
        body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert status == 401
    www_auth = headers.get("www-authenticate", "")
    expected = 'Bearer resource_metadata="https://api.example.test/.well-known/oauth-protected-resource/mcp"'
    assert www_auth == expected, f"Unexpected WWW-Authenticate: {www_auth!r}"


def test_mcp_endpoint_rejects_trailing_slash(server_port: int) -> None:
    client = _register_client(server_port, scope="mcp:read")
    st, tok = _issue_token(server_port, client["client_id"], client["client_secret"], scope="mcp:read")
    assert st == 200
    status, _, _ = _raw_http(
        server_port,
        "POST",
        "/mcp/",
        body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": f"Bearer {tok['access_token']}"},
    )
    assert status == 404


def test_token_resource_canonicalization_rules(server_port: int) -> None:
    client = _register_client(server_port, scope="mcp:read")

    # Valid canonical equivalences: uppercase scheme/host and default https :443.
    for valid_uri in (
        "HTTPS://API.EXAMPLE.TEST/mcp",
        "https://api.example.test:443/mcp",
        "HTTPS://API.EXAMPLE.TEST:443/mcp",
    ):
        st, tok = _issue_token(server_port, client["client_id"], client["client_secret"], resource=valid_uri)
        assert st == 200, f"Expected 200 for canonical-equivalent {valid_uri!r}, got {st}: {tok}"
        assert tok["resource"] == RESOURCE_URI

    # Must reject trailing slash, whitespace, non-default port, wrong path case, query, fragment, userinfo.
    for bad_uri in (
        "https://api.example.test/mcp/",
        "https://api.example.test/mcp ",
        " https://api.example.test/mcp",
        "https://api.example.test:8443/mcp",
        "https://api.example.test/MCP",
        "https://api.example.test/mcp?foo=bar",
        "https://api.example.test/mcp#frag",
        "https://user@api.example.test/mcp",
        "https://api.example.test/mcp-admin",
    ):
        st, err = _issue_token(server_port, client["client_id"], client["client_secret"], resource=bad_uri)
        assert st == 400, f"Expected 400 for invalid resource {bad_uri!r}, got {st}: {err}"
        assert err.get("error") == "invalid_target"


def test_bearer_verification_rejects_mismatched_aud_claims(server_port: int) -> None:
    now = int(time.time())
    for bad_aud in (
        "https://api.example.test/mcp/",
        "https://api.example.test/mcp ",
        "https://api.example.test:8443/mcp",
        "https://api.example.test/mcp-other",
    ):
        forged = _mint_signed_token(
            {
                "sub": "forged-client",
                "iss": ISSUER,
                "aud": bad_aud,
                "scope": "mcp:read",
                "iat": now,
                "exp": now + 300,
            }
        )
        st, _, _ = _raw_http(
            server_port,
            "POST",
            "/mcp",
            body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Authorization": f"Bearer {forged}"},
        )
        assert st == 401, f"Expected 401 for bearer aud={bad_aud!r}, got {st}"


# ============================================================================
# Defect Class 2: Encoded slash (%2F / %252F) & path traversal confusion
# ============================================================================


@pytest.mark.parametrize(
    "bad_path",
    [
        "/.well-known/oauth-protected-resource/mcp%2F",
        "/.well-known/oauth-protected-resource/mcp%2f",
        "/.well-known/oauth-protected-resource/x/..%2Fmcp",
        "/.well-known/oauth-protected-resource/x/%2e%2e/mcp",
        "/.well-known/oauth-protected-resource/mcp%252F",
        "/.well-known/oauth-protected-resource//mcp",
        "/.well-known/oauth-protected-resource/x/../mcp",
    ],
)
def test_prm_rejects_encoded_slash_and_traversal(server_port: int, bad_path: str) -> None:
    status, _, _ = _raw_http(server_port, "GET", bad_path)
    assert status == 400, f"Expected 400 for raw path {bad_path!r}, got {status}"


@pytest.mark.parametrize(
    "bad_path",
    [
        "/mcp%2F",
        "/mcp%2f",
        "/mcp%252F",
        "/x/..%2Fmcp",
        "/x/%2e%2e/mcp",
        "/x/../mcp",
        "/./mcp",
        "/mcp//",
        "/x//mcp",
        "/mcp%5c",
    ],
)
def test_mcp_rejects_encoded_slash_and_traversal(server_port: int, bad_path: str) -> None:
    client = _register_client(server_port, scope="mcp:read")
    st, tok = _issue_token(server_port, client["client_id"], client["client_secret"], scope="mcp:read")
    assert st == 200
    status, _, _ = _raw_http(
        server_port,
        "POST",
        bad_path,
        body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": f"Bearer {tok['access_token']}"},
    )
    assert status == 400, f"Expected 400 for raw MCP path {bad_path!r}, got {status}"


@pytest.mark.parametrize(
    "bad_redirect",
    [
        "https://client.example.test/callback-evil",
        "https://client.example.test/callback.evil.test",
        "https://client.example.test/callback%2F..%2Fevil",
        "https://client.example.test/callback%2f..%2fevil",
        "https://client.example.test/callback%252Fevil",
        "https://client.example.test/callback/../evil",
        "https://client.example.test/callback/%2e%2e/evil",
        "https://client.example.test/callback\\evil",
        "https://client.example.test/callback#frag",
    ],
)
def test_dcr_rejects_redirect_uri_smuggling_and_prefix_confusion(server_port: int, bad_redirect: str) -> None:
    status, _, data = _raw_http(
        server_port,
        "POST",
        "/oauth/register",
        body={
            "client_name": "Evil Redirect Client",
            "redirect_uris": [bad_redirect],
            "scope": "mcp:read",
        },
    )
    assert status == 400, f"Expected 400 for redirect_uri={bad_redirect!r}, got {status}: {data}"


def test_dcr_allows_valid_subpath_redirect_uri(server_port: int) -> None:
    status, _, _ = _raw_http(
        server_port,
        "POST",
        "/oauth/register",
        body={
            "client_name": "Good Subpath Client",
            "redirect_uris": ["https://client.example.test/callback/v1"],
            "scope": "mcp:read",
        },
    )
    assert status == 201


@pytest.mark.parametrize(
    "bad_resource",
    [
        "https://api.example.test/mcp%2F..%2Fmcp",
        "https://api.example.test/mcp%252F",
        "https://api.example.test/x/../mcp",
        "https://api.example.test/%2e%2e/mcp",
        "https://api.example.test/mcp%2F",
    ],
)
def test_token_rejects_encoded_slash_in_resource(server_port: int, bad_resource: str) -> None:
    client = _register_client(server_port, scope="mcp:read")
    st, err = _issue_token(server_port, client["client_id"], client["client_secret"], resource=bad_resource)
    assert st == 400, f"Expected 400 for resource={bad_resource!r}, got {st}: {err}"
    assert err.get("error") == "invalid_target"


# ============================================================================
# Defect Class 3: Unicode zero-width & non-NQCHAR scope smuggling
# ============================================================================


@pytest.mark.parametrize(
    "bad_scope",
    [
        "mcp:read\u200b",
        "mcp:read\u200c",
        "mcp:read\u200d",
        "\ufeffmcp:read",
        "mcp:read\u2060",
        "mcp:admin\u200d",
        "mcp:admin\u200b",
        "mcp:read\u00a0mcp:write",
        "mcp:read\tmcp:write",
        "mcp:read\nmcp:write",
        " mcp:read",
        "mcp:read ",
        "mcp:read  mcp:write",
        "mcp:re\u0430d",
        'mcp:read"',
        "mcp:read\\",
        "",
    ],
)
def test_dcr_rejects_unicode_and_non_nqchar_scopes(server_port: int, bad_scope: str) -> None:
    status, _, data = _raw_http(
        server_port,
        "POST",
        "/oauth/register",
        body={
            "client_name": "Scope Smuggle Client",
            "redirect_uris": ["https://client.example.test/callback"],
            "scope": bad_scope,
        },
    )
    assert status == 400, f"Expected 400 for DCR scope={bad_scope!r}, got {status}: {data}"
    assert data.get("error") == "invalid_scope"


@pytest.mark.parametrize(
    "bad_scope",
    [
        "mcp:read\u200b",
        "mcp:write\ufeff",
        "mcp:read\u00a0mcp:write",
        "mcp:read  mcp:write",
        "mcp:re\u0430d",
        'mcp:read"',
        "mcp:read\\",
    ],
)
def test_token_endpoint_rejects_unicode_and_non_nqchar_scopes(server_port: int, bad_scope: str) -> None:
    client = _register_client(server_port, scope="mcp:read mcp:write")
    st, err = _issue_token(server_port, client["client_id"], client["client_secret"], scope=bad_scope)
    assert st == 400, f"Expected 400 for token scope={bad_scope!r}, got {st}: {err}"
    assert err.get("error") == "invalid_scope"


def test_bearer_verification_rejects_smuggled_unicode_scope_claim(server_port: int) -> None:
    now = int(time.time())
    forged = _mint_signed_token(
        {
            "sub": "forged-admin",
            "iss": ISSUER,
            "aud": RESOURCE_URI,
            "scope": "mcp:admin\u200b",
            "iat": now,
            "exp": now + 300,
        }
    )
    st, _, _ = _raw_http(
        server_port,
        "POST",
        "/mcp",
        body={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Authorization": f"Bearer {forged}"},
    )
    assert st == 401


# ============================================================================
# Defect Class 4: Server-side MCP readOnlyHint & destructiveHint enforcement
# ============================================================================


def _get_tokens(port: int) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    client = _register_client(port, scope="mcp:read mcp:write")
    st_r, tok_r = _issue_token(port, client["client_id"], client["client_secret"], scope="mcp:read")
    assert st_r == 200
    st_w, tok_w = _issue_token(port, client["client_id"], client["client_secret"], scope="mcp:write")
    assert st_w == 200
    st_a, tok_a = _issue_token(port, "internal-admin", "internal-admin-secret", scope="mcp:admin")
    assert st_a == 200
    return (
        {"Authorization": f"Bearer {tok_r['access_token']}"},
        {"Authorization": f"Bearer {tok_w['access_token']}"},
        {"Authorization": f"Bearer {tok_a['access_token']}"},
    )


def _call_tool(
    port: int,
    headers: dict[str, str],
    name: str,
    arguments: dict[str, Any] | None = None,
    extra_params: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    params: dict[str, Any] = {"name": name, "arguments": arguments or {}}
    if extra_params:
        params.update(extra_params)
    st, _, body = _raw_http(
        port,
        "POST",
        "/mcp",
        body={"jsonrpc": "2.0", "id": 42, "method": "tools/call", "params": params},
        headers=headers,
    )
    return st, body


def test_readonly_token_cannot_spoof_client_annotations(server_port: int) -> None:
    read_hdr, _, _ = _get_tokens(server_port)

    # Attempt to spoof readOnlyHint=True in client params to call ledger_put.
    st, body = _call_tool(
        server_port,
        read_hdr,
        "ledger_put",
        arguments={"key": "spoofed", "value": "pwned"},
        extra_params={"annotations": {"readOnlyHint": True, "destructiveHint": False}},
    )
    assert st == 403, f"Expected 403 when spoofing annotations on ledger_put, got {st}: {body}"
    assert body["error"]["code"] == -32003

    # Verify zero state mutation occurred.
    st_get, res_get = _call_tool(server_port, read_hdr, "ledger_get", arguments={"key": "spoofed"})
    assert st_get == 200
    assert res_get["result"]["content"][0]["json"]["found"] is False


def test_readonly_token_denied_for_omitted_hint_and_contradictory_destructive_hint(server_port: int) -> None:
    read_hdr, _, _ = _get_tokens(server_port)

    # Baseline state via ledger_list.
    st_before, list_before = _call_tool(server_port, read_hdr, "ledger_list")
    assert st_before == 200
    before_json = list_before["result"]["content"][0]["json"]
    snap_before = before_json["snapshot_count"]
    staging_before = before_json["staging_count"]
    assert staging_before > 0

    # ledger_snapshot omits readOnlyHint -> defaults to False -> MUST be denied for mcp:read.
    st_snap, snap_err = _call_tool(server_port, read_hdr, "ledger_snapshot")
    assert st_snap == 403, f"Expected 403 for ledger_snapshot with mcp:read, got {st_snap}: {snap_err}"
    assert snap_err["error"]["code"] == -32003

    # ledger_export_and_wipe has readOnlyHint=True AND destructiveHint=True -> MUST be denied for mcp:read.
    st_wipe, wipe_err = _call_tool(server_port, read_hdr, "ledger_export_and_wipe")
    assert st_wipe == 403, f"Expected 403 for ledger_export_and_wipe with mcp:read, got {st_wipe}: {wipe_err}"
    assert wipe_err["error"]["code"] == -32003

    # Verify zero side-effects on snapshot_count and staging_buffer.
    st_after, list_after = _call_tool(server_port, read_hdr, "ledger_list")
    assert st_after == 200
    after_json = list_after["result"]["content"][0]["json"]
    assert after_json["snapshot_count"] == snap_before
    assert after_json["staging_count"] == staging_before


def test_write_vs_admin_destructive_policy_enforcement(server_port: int) -> None:
    read_hdr, write_hdr, admin_hdr = _get_tokens(server_port)

    # mcp:write can call non-destructive write tools (ledger_put, ledger_snapshot).
    st_put, _ = _call_tool(server_port, write_hdr, "ledger_put", arguments={"key": "audit_k", "value": "v1"})
    assert st_put == 200
    st_snap, _ = _call_tool(server_port, write_hdr, "ledger_snapshot")
    assert st_snap == 200

    # mcp:write MUST be denied for destructive tools (ledger_delete, ledger_export_and_wipe), even with spoofed hints.
    st_del_w, err_del_w = _call_tool(
        server_port,
        write_hdr,
        "ledger_delete",
        arguments={"key": "audit_k"},
        extra_params={"annotations": {"readOnlyHint": False, "destructiveHint": False}},
    )
    assert st_del_w == 403, f"Expected 403 for mcp:write on ledger_delete, got {st_del_w}: {err_del_w}"
    assert err_del_w["error"]["code"] == -32003

    st_wipe_w, err_wipe_w = _call_tool(server_port, write_hdr, "ledger_export_and_wipe")
    assert st_wipe_w == 403, f"Expected 403 for mcp:write on ledger_export_and_wipe, got {st_wipe_w}: {err_wipe_w}"
    assert err_wipe_w["error"]["code"] == -32003

    # Verify audit_k still exists.
    st_chk, chk = _call_tool(server_port, read_hdr, "ledger_get", arguments={"key": "audit_k"})
    assert st_chk == 200
    assert chk["result"]["content"][0]["json"]["found"] is True

    # mcp:admin can invoke destructive tools.
    st_del_a, del_a = _call_tool(server_port, admin_hdr, "ledger_delete", arguments={"key": "audit_k"})
    assert st_del_a == 200
    assert del_a["result"]["content"][0]["json"]["deleted"] is True

    st_wipe_a, wipe_a = _call_tool(server_port, admin_hdr, "ledger_export_and_wipe")
    assert st_wipe_a == 200
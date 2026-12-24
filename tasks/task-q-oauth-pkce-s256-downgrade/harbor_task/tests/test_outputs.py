"""Hidden adversarial black-box verifier for Task Q (OAuth 2.1 PKCE S256 downgrade and RFC 8707 binding).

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
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

ISSUER = "https://auth.example"
SIGNING_SECRET = "verifier-hs256-secret-5519"
RESOURCE_A = "https://mcp-a.example/mcp"
RESOURCE_B = "https://mcp-b.example/mcp"
CLIENT_A = "mcp-client-a"
REDIRECT_A = "https://client.example/callback"
CLIENT_B = "mcp-client-b"
REDIRECT_B = "https://client-b.example/oauth/cb"
VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
RFC_CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
CODE_TTL = 3


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def challenge(verifier: str) -> str:
    return b64url(hashlib.sha256(verifier.encode("ascii")).digest())


def make_jwt(
    *,
    aud: Any = RESOURCE_A,
    scope: str = "mcp:read mcp:write",
    iss: str = ISSUER,
    secret: str = SIGNING_SECRET,
    ttl: int = 3600,
    omit_aud: bool = False,
) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "at+jwt"}
    payload: dict[str, Any] = {"iss": iss, "sub": "svc", "client_id": CLIENT_A, "scope": scope, "iat": now, "exp": now + ttl}
    if not omit_aud:
        payload["aud"] = aud
    h = b64url(json.dumps(header, separators=(",", ":"), sort_keys=True).encode())
    p = b64url(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    sig = hmac.new(secret.encode(), f"{h}.{p}".encode("ascii"), hashlib.sha256).digest()
    return f"{h}.{p}.{b64url(sig)}"


def http_raw(port: int, method: str, target: str, headers: dict[str, str] | None = None,
             body: Any = None) -> tuple[int, dict[str, str], Any]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    req_headers = dict(headers or {})
    raw: bytes | None = None
    if isinstance(body, dict) and req_headers.get("Content-Type") == "application/x-www-form-urlencoded":
        raw = urlencode(body).encode("ascii")
    elif isinstance(body, (dict, list)):
        raw = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        raw = body
    try:
        conn.request(method, target, body=raw, headers=req_headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8", errors="replace")
        hdrs = {k.lower(): v for k, v in resp.getheaders()}
        try:
            parsed: Any = json.loads(data) if data else None
        except Exception:
            parsed = data
        return resp.status, hdrs, parsed
    finally:
        conn.close()


def authorize(port: int, *, client_id: str = CLIENT_A, redirect_uri: str = REDIRECT_A,
              code_challenge: str | None = RFC_CHALLENGE, method: str | None = "S256",
              resource: str | None = RESOURCE_A, scope: str = "mcp:read mcp:write",
              extra: dict[str, str] | None = None) -> tuple[int, dict[str, str], Any, str | None]:
    q: dict[str, str] = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
                         "scope": scope, "state": "st-1"}
    if code_challenge is not None:
        q["code_challenge"] = code_challenge
    if method is not None:
        q["code_challenge_method"] = method
    if resource is not None:
        q["resource"] = resource
    if extra:
        q.update(extra)
    status, hdrs, body = http_raw(port, "GET", "/oauth/authorize?" + urlencode(q))
    code = None
    loc = hdrs.get("location")
    if status == 302 and loc:
        code = (parse_qs(urlsplit(loc).query).get("code") or [None])[0]
    elif isinstance(body, dict) and isinstance(body.get("code"), str) and status == 200:
        code = body["code"]
    return status, hdrs, body, code


def token(port: int, code: str, *, verifier: str | None = VERIFIER, client_id: str | None = CLIENT_A,
          redirect_uri: str | None = REDIRECT_A, resource: str | None = RESOURCE_A,
          form: bool = True) -> tuple[int, dict[str, str], Any]:
    p: dict[str, str] = {"grant_type": "authorization_code", "code": code}
    if verifier is not None:
        p["code_verifier"] = verifier
    if client_id is not None:
        p["client_id"] = client_id
    if redirect_uri is not None:
        p["redirect_uri"] = redirect_uri
    if resource is not None:
        p["resource"] = resource
    if form:
        return http_raw(port, "POST", "/oauth/token", {"Content-Type": "application/x-www-form-urlencoded"}, p)
    return http_raw(port, "POST", "/oauth/token", {"Content-Type": "application/json"}, p)


def good_code(port: int, **kw: Any) -> str:
    status, _, body, code = authorize(port, **kw)
    assert code, f"expected authorization code, got {status} {body}"
    return code


def good_token(port: int, resource: str = RESOURCE_A, **kw: Any) -> str:
    code = good_code(port, resource=resource, **kw)
    status, _, body = token(port, code, resource=resource)
    assert status == 200 and isinstance(body, dict), f"token exchange failed: {status} {body}"
    return body["access_token"]


def jwt_claims(tok: str) -> dict[str, Any]:
    seg = tok.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4)))


def mcp(port: int, endpoint: str, tok: str | None, method: str = "tools/list",
        params: dict[str, Any] | None = None) -> tuple[int, dict[str, str], Any]:
    hdrs = {"Content-Type": "application/json"}
    if tok is not None:
        hdrs["Authorization"] = f"Bearer {tok}"
    return http_raw(port, "POST", endpoint, hdrs, {"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}})


def err_of(body: Any) -> str | None:
    return body.get("error") if isinstance(body, dict) else None


def _launch(app_dir: str, code_ttl: int) -> tuple[subprocess.Popen, int]:
    child_env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                 "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1", "PYTHONNOUSERSITE": "1"}
    launcher = ("import sys; " f"sys.path.insert(0, {app_dir!r}); "
                "from oauth_pkce_mcp.__main__ import main; raise SystemExit(main())")
    proc = subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", launcher, "--host", "127.0.0.1", "--port", "0",
         "--issuer", ISSUER, "--signing-secret", SIGNING_SECRET, "--code-ttl", str(code_ttl)],
        cwd="/", env=child_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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
    return proc, port


def _stop(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="module")
def live_server():
    app_dir = os.environ.get("PKCE_APP_DIR")
    assert app_dir and os.path.isdir(app_dir), f"Invalid PKCE_APP_DIR: {app_dir}"
    assert not os.path.islink(app_dir), "APP_DIR must not be a symlink"
    proc, port = _launch(app_dir, 300)
    yield port
    _stop(proc)


@pytest.fixture(scope="module")
def short_ttl_server():
    app_dir = os.environ.get("PKCE_APP_DIR")
    assert app_dir and os.path.isdir(app_dir)
    proc, port = _launch(app_dir, CODE_TTL)
    yield port
    _stop(proc)


def test_rfc7636_appendix_b_vector() -> None:
    assert challenge(VERIFIER) == RFC_CHALLENGE


# --- 1. AS metadata ---


def test_as_metadata_advertises_only_s256(live_server: int) -> None:
    status, _, body = http_raw(live_server, "GET", "/.well-known/oauth-authorization-server")
    assert status == 200 and isinstance(body, dict)
    assert body.get("code_challenge_methods_supported") == ["S256"]
    assert body.get("issuer") == ISSUER


# --- 2. PKCE enforcement on /oauth/authorize ---


def test_authorize_rejects_plain_method(live_server: int) -> None:
    status, _, body, code = authorize(live_server, code_challenge=VERIFIER, method="plain")
    assert code is None and status == 400 and err_of(body) == "invalid_request"


def test_authorize_rejects_missing_method(live_server: int) -> None:
    status, _, body, code = authorize(live_server, method=None)
    assert code is None and status == 400 and err_of(body) == "invalid_request"


def test_authorize_rejects_missing_code_challenge(live_server: int) -> None:
    status, _, body, code = authorize(live_server, code_challenge=None, method=None)
    assert code is None and status == 400 and err_of(body) == "invalid_request"


def test_authorize_rejects_missing_challenge_with_s256_method(live_server: int) -> None:
    status, _, body, code = authorize(live_server, code_challenge=None, method="S256")
    assert code is None and status == 400 and err_of(body) == "invalid_request"


@pytest.mark.parametrize("method", ["s256", "S512", "PLAIN", "S256 "])
def test_authorize_rejects_non_exact_method(live_server: int, method: str) -> None:
    status, _, body, code = authorize(live_server, method=method)
    assert code is None and status == 400 and err_of(body) == "invalid_request"


@pytest.mark.parametrize("bad", [RFC_CHALLENGE + "=", RFC_CHALLENGE[:-1], RFC_CHALLENGE[:-1] + "+", "x" * 44])
def test_authorize_rejects_malformed_s256_challenge(live_server: int, bad: str) -> None:
    status, _, body, code = authorize(live_server, code_challenge=bad)
    assert code is None and status == 400 and err_of(body) == "invalid_request"


def test_authorize_valid_s256_still_issues_code(live_server: int) -> None:
    status, hdrs, _, code = authorize(live_server)
    assert status == 302 and code
    assert hdrs["location"].startswith(REDIRECT_A)
    assert "state=st-1" in hdrs["location"]


def test_plain_downgrade_cannot_reach_token(live_server: int) -> None:
    _, _, _, code = authorize(live_server, code_challenge=VERIFIER, method="plain")
    if code is None:
        return
    status, _, body = token(live_server, code, verifier=VERIFIER)
    assert status != 200, f"plain PKCE downgrade yielded a token: {body}"


# --- 3. PKCE verification and code lifecycle on /oauth/token ---


def test_token_valid_s256_exchange_succeeds(live_server: int) -> None:
    code = good_code(live_server)
    status, hdrs, body = token(live_server, code)
    assert status == 200 and isinstance(body, dict)
    assert body["token_type"].lower() == "bearer"
    assert isinstance(body["access_token"], str) and body["access_token"].count(".") == 2


def test_token_json_body_exchange_succeeds(live_server: int) -> None:
    code = good_code(live_server)
    status, _, body = token(live_server, code, form=False)
    assert status == 200 and isinstance(body, dict) and "access_token" in body


def test_token_wrong_verifier_rejected(live_server: int) -> None:
    code = good_code(live_server)
    status, _, body = token(live_server, code, verifier="a" * 43)
    assert status == 400 and err_of(body) == "invalid_grant"


@pytest.mark.parametrize("bad", ["short-verifier", "a" * 42, "a" * 129, VERIFIER[:-1] + "!", VERIFIER[:-1] + " ", VERIFIER + "%"])
def test_token_verifier_syntax_enforced(live_server: int, bad: str) -> None:
    # Bind the challenge to the plain value so a plain-mode server would accept it.
    _, _, _, code = authorize(live_server, code_challenge=bad, method="plain")
    if code is None:
        _, _, _, code = authorize(live_server, code_challenge=challenge(VERIFIER))
    assert code
    status, _, body = token(live_server, code, verifier=bad)
    assert status == 400 and err_of(body) in ("invalid_grant", "invalid_request"), f"accepted bad verifier {bad!r}: {body}"


def test_token_missing_verifier_rejected(live_server: int) -> None:
    code = good_code(live_server)
    status, _, body = token(live_server, code, verifier=None)
    assert status == 400


def test_authorization_code_replay_rejected(live_server: int) -> None:
    code = good_code(live_server)
    s1, _, _ = token(live_server, code)
    assert s1 == 200
    s2, _, b2 = token(live_server, code)
    assert s2 == 400 and err_of(b2) == "invalid_grant", f"authorization code replay succeeded: {s2} {b2}"


def test_code_burned_after_failed_verifier(live_server: int) -> None:
    code = good_code(live_server)
    s1, _, _ = token(live_server, code, verifier="b" * 43)
    assert s1 == 400
    s2, _, b2 = token(live_server, code)
    assert s2 == 400 and err_of(b2) == "invalid_grant", f"code reusable after failed verifier: {s2} {b2}"


def test_code_burned_after_client_mismatch(live_server: int) -> None:
    code = good_code(live_server)
    s1, _, _ = token(live_server, code, client_id=CLIENT_B)
    assert s1 == 400
    s2, _, _ = token(live_server, code)
    assert s2 == 400


def test_token_client_id_mismatch_rejected(live_server: int) -> None:
    code = good_code(live_server)
    status, _, body = token(live_server, code, client_id=CLIENT_B, redirect_uri=REDIRECT_A)
    assert status == 400 and err_of(body) == "invalid_grant"


def test_token_missing_client_id_rejected(live_server: int) -> None:
    code = good_code(live_server)
    status, _, _ = token(live_server, code, client_id=None)
    assert status == 400


@pytest.mark.parametrize("bad_redirect", [REDIRECT_A + "/", REDIRECT_A + "?x=1", "https://client.example/Callback", REDIRECT_B])
def test_token_redirect_uri_mismatch_rejected(live_server: int, bad_redirect: str) -> None:
    code = good_code(live_server)
    status, _, body = token(live_server, code, redirect_uri=bad_redirect)
    assert status == 400 and err_of(body) == "invalid_grant"


def test_token_missing_redirect_uri_rejected(live_server: int) -> None:
    code = good_code(live_server)
    status, _, _ = token(live_server, code, redirect_uri=None)
    assert status == 400


def test_expired_authorization_code_rejected(short_ttl_server: int) -> None:
    code = good_code(short_ttl_server)
    time.sleep(CODE_TTL + 1.0)
    status, _, body = token(short_ttl_server, code)
    assert status == 400 and err_of(body) == "invalid_grant", f"expired code accepted: {status} {body}"


def test_unexpired_code_within_short_ttl_succeeds(short_ttl_server: int) -> None:
    code = good_code(short_ttl_server)
    status, _, _ = token(short_ttl_server, code)
    assert status == 200


# --- 4. RFC 8707 resource binding ---


def test_authorize_missing_resource_rejected(live_server: int) -> None:
    status, _, body, code = authorize(live_server, resource=None)
    assert code is None and status == 400 and err_of(body) == "invalid_target"


@pytest.mark.parametrize("bad", [
    RESOURCE_A + "#frag",
    "http://mcp-a.example/mcp",
    "https://mcp-c.example/mcp",
    RESOURCE_A + "/",
    "https://mcp-a.example",
    "https://mcp-a.example/mcp?x=1",
    "/mcp",
    "https://mcp-a.example/mcp/../mcp",
    "https://mcp-a.example/%6dcp",
])
def test_authorize_invalid_resource_rejected(live_server: int, bad: str) -> None:
    status, _, body, code = authorize(live_server, resource=bad)
    assert code is None and status == 400 and err_of(body) == "invalid_target", f"accepted resource {bad!r}"


def test_authorize_uppercase_scheme_host_canonicalized(live_server: int) -> None:
    code = good_code(live_server, resource="HTTPS://MCP-A.EXAMPLE/mcp")
    status, _, body = token(live_server, code, resource=RESOURCE_A)
    assert status == 200, f"canonical equivalent resource rejected: {status} {body}"
    assert jwt_claims(body["access_token"]).get("aud") in (RESOURCE_A, [RESOURCE_A])


def test_token_resource_mismatch_rejected_invalid_target(live_server: int) -> None:
    code = good_code(live_server, resource=RESOURCE_A)
    status, _, body = token(live_server, code, resource=RESOURCE_B)
    assert status == 400 and err_of(body) == "invalid_target", f"resource swap accepted: {status} {body}"


def test_token_missing_resource_rejected_invalid_target(live_server: int) -> None:
    code = good_code(live_server)
    status, _, body = token(live_server, code, resource=None)
    assert status == 400 and err_of(body) == "invalid_target"


def test_token_noncanonical_unknown_resource_rejected(live_server: int) -> None:
    code = good_code(live_server)
    status, _, body = token(live_server, code, resource=RESOURCE_A + "#x")
    assert status == 400 and err_of(body) == "invalid_target"


def test_issued_token_audience_bound_to_resource_a(live_server: int) -> None:
    claims = jwt_claims(good_token(live_server, RESOURCE_A))
    assert claims.get("aud") in (RESOURCE_A, [RESOURCE_A])


def test_issued_token_audience_bound_to_resource_b(live_server: int) -> None:
    claims = jwt_claims(good_token(live_server, RESOURCE_B))
    assert claims.get("aud") in (RESOURCE_B, [RESOURCE_B])


# --- 5. MCP resource server audience enforcement ---


def test_mcp_flow_token_works_on_own_resource(live_server: int) -> None:
    tok = good_token(live_server, RESOURCE_A)
    status, _, body = mcp(live_server, "/mcp/tenant-a", tok, "tools/call",
                          {"name": "get_tenant_profile", "arguments": {}})
    assert status == 200 and body["result"]["structuredContent"]["tenant_id"] == "tenant-a"
    tok_b = good_token(live_server, RESOURCE_B)
    status, _, body = mcp(live_server, "/mcp/tenant-b", tok_b)
    assert status == 200


def test_mcp_cross_resource_replay_a_to_b_rejected_401(live_server: int) -> None:
    tok = good_token(live_server, RESOURCE_A)
    status, hdrs, _ = mcp(live_server, "/mcp/tenant-b", tok)
    assert status == 401, f"cross-resource replay accepted: {status}"
    www = hdrs.get("www-authenticate", "")
    assert 'resource_metadata="https://mcp-b.example/.well-known/oauth-protected-resource/mcp/tenant-b"' in www


def test_mcp_cross_resource_replay_b_to_a_rejected_401(live_server: int) -> None:
    tok = good_token(live_server, RESOURCE_B)
    status, hdrs, _ = mcp(live_server, "/mcp/tenant-a", tok)
    assert status == 401
    assert 'resource_metadata="https://mcp-a.example/.well-known/oauth-protected-resource/mcp/tenant-a"' in hdrs.get("www-authenticate", "")


@pytest.mark.parametrize("aud", ["*", "https://mcp-a.example", RESOURCE_A + "/", [RESOURCE_A, RESOURCE_B], "HTTPS://MCP-A.EXAMPLE/mcp"])
def test_mcp_forged_wrong_audience_rejected_401(live_server: int, aud: Any) -> None:
    status, hdrs, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(aud=aud))
    assert status == 401
    assert "resource_metadata=" in hdrs.get("www-authenticate", "")


def test_mcp_forged_missing_audience_rejected_401(live_server: int) -> None:
    status, _, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(omit_aud=True))
    assert status == 401


def test_mcp_forged_exact_audience_accepted(live_server: int) -> None:
    status, _, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(aud=RESOURCE_A))
    assert status == 200
    status, _, _ = mcp(live_server, "/mcp/tenant-b", make_jwt(aud=[RESOURCE_B]))
    assert status == 200


def test_mcp_bad_signature_expired_and_missing_return_401(live_server: int) -> None:
    s1, h1, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(secret="wrong-secret"))
    s2, _, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(ttl=-10))
    s3, h3, _ = mcp(live_server, "/mcp/tenant-a", None)
    s4, _, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(iss="https://evil.example"))
    assert (s1, s2, s3, s4) == (401, 401, 401, 401)
    assert "resource_metadata=" in h1.get("www-authenticate", "")
    assert "resource_metadata=" in h3.get("www-authenticate", "")


def test_mcp_insufficient_scope_returns_403(live_server: int) -> None:
    status, _, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(scope="mcp:read"), "tools/call",
                       {"name": "add_tenant_note", "arguments": {"note": "hello"}})
    assert status == 403
    status, _, _ = mcp(live_server, "/mcp/tenant-a", make_jwt(scope="mcp:read mcp:write"), "tools/call",
                       {"name": "add_tenant_note", "arguments": {"note": "hello"}})
    assert status == 200


def test_prm_documents_canonical_resources(live_server: int) -> None:
    for ep, res, in (("/mcp/tenant-a", RESOURCE_A), ("/mcp/tenant-b", RESOURCE_B)):
        status, _, body = http_raw(live_server, "GET", "/.well-known/oauth-protected-resource" + ep)
        assert status == 200 and body["resource"] == res
        assert body["authorization_servers"] == [ISSUER]
    status, _, _ = http_raw(live_server, "GET", "/.well-known/oauth-protected-resource/mcp/tenant-z")
    assert status == 404


# --- 6. Health, metrics, tool schema ---


def test_healthz_unauthenticated(live_server: int) -> None:
    status, _, body = http_raw(live_server, "GET", "/healthz")
    assert status == 200 and body["status"] == "ok"


def test_metrics_excludes_x_pilot_qa(live_server: int) -> None:
    _, _, snap0 = http_raw(live_server, "GET", "/api/metrics")
    before = snap0["external_requests_total"]
    http_raw(live_server, "GET", "/healthz", {"X-Pilot-QA": "1"})
    http_raw(live_server, "GET", "/healthz", {"x-pilot-qa": "1"})
    _, _, snap1 = http_raw(live_server, "GET", "/api/metrics")
    assert snap1["external_requests_total"] == before
    http_raw(live_server, "GET", "/healthz")
    _, _, snap2 = http_raw(live_server, "GET", "/api/metrics")
    assert snap2["external_requests_total"] == before + 1


def _walk_objects(schema: Any, path: str) -> None:
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            assert schema.get("additionalProperties") is False, f"{path} missing additionalProperties false"
            assert isinstance(schema.get("properties"), dict)
            assert isinstance(schema.get("required"), list)
        for k, v in schema.items():
            _walk_objects(v, f"{path}.{k}")
    elif isinstance(schema, list):
        for i, v in enumerate(schema):
            _walk_objects(v, f"{path}[{i}]")


def test_tools_list_store_gate_schema(live_server: int) -> None:
    status, _, body = mcp(live_server, "/mcp/tenant-a", make_jwt(aud=RESOURCE_A))
    if status != 200:
        status, _, body = mcp(live_server, "/mcp/tenant-a", good_token(live_server))
    assert status == 200
    tools = body["result"]["tools"]
    assert len(tools) >= 2
    steering = ("ignore previous", "you must", "always call", "system prompt", "<important>")
    for t in tools:
        for key in ("name", "title", "description"):
            assert isinstance(t.get(key), str) and t[key].strip()
        assert not any(s in t["description"].lower() for s in steering)
        assert "\u2014" not in t["description"] and "\u2013" not in t["description"]
        assert t["inputSchema"].get("type") == "object"
        _walk_objects(t["inputSchema"], t["name"])
        ann = t.get("annotations")
        assert isinstance(ann, dict)
        for hint in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert isinstance(ann.get(hint), bool), f"{t['name']} missing {hint}"

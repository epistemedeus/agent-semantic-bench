#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/oauth_pkce_mcp"

cat > "${PKG}/pkce.py" <<'PY'
"""PKCE helpers (RFC 7636) with mandatory S256 enforcement."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re

VERIFIER_RE = re.compile(r"\A[A-Za-z0-9\-._~]{43,128}\Z")
CHALLENGE_RE = re.compile(r"\A[A-Za-z0-9\-_]{43}\Z")


def b64url_nopad(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def s256_challenge(code_verifier: str) -> str:
    return b64url_nopad(hashlib.sha256(code_verifier.encode("ascii")).digest())


def valid_code_challenge(code_challenge: object) -> bool:
    return isinstance(code_challenge, str) and CHALLENGE_RE.match(code_challenge) is not None


def valid_code_verifier(code_verifier: object) -> bool:
    return isinstance(code_verifier, str) and VERIFIER_RE.match(code_verifier) is not None


def verify_pkce(code_verifier: str | None, code_challenge: str | None, method: str | None) -> bool:
    """Only S256 is accepted; verifier syntax is enforced; comparison is constant time."""
    if method != "S256":
        return False
    if not valid_code_challenge(code_challenge) or not valid_code_verifier(code_verifier):
        return False
    assert isinstance(code_verifier, str) and isinstance(code_challenge, str)
    return hmac.compare_digest(s256_challenge(code_verifier).encode("ascii"), code_challenge.encode("ascii"))
PY

cat > "${PKG}/tokens.py" <<'PY'
"""HMAC-SHA256 bearer access token issuance and exact RFC 8707 audience verification."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import time
from typing import Any


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(segment: str) -> bytes:
    if not segment or "=" in segment:
        raise ValueError("padded or empty segment")
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def issue_token(
    *,
    signing_secret: str,
    issuer: str,
    subject: str,
    audience: str,
    client_id: str,
    scope: str,
    ttl_seconds: int = 3600,
    now: int | None = None,
) -> str:
    if not isinstance(audience, str) or not audience or audience == "*":
        raise ValueError("access tokens must be bound to one exact resource audience")
    ts = int(time.time()) if now is None else int(now)
    header = {"alg": "HS256", "typ": "at+jwt"}
    payload: dict[str, Any] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "client_id": client_id,
        "scope": scope,
        "iat": ts,
        "exp": ts + ttl_seconds,
    }
    h = b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p = b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(signing_secret.encode("utf-8"), f"{h}.{p}".encode("ascii"), hashlib.sha256).digest()
    return f"{h}.{p}.{b64url_encode(sig)}"


@dataclass(frozen=True)
class TokenCheck:
    ok: bool
    status_code: int = 200
    error: str | None = None
    description: str | None = None
    claims: dict[str, Any] | None = None


def _audience_matches(aud: Any, expected: str) -> bool:
    if isinstance(aud, str):
        return hmac.compare_digest(aud.encode("utf-8"), expected.encode("utf-8"))
    if isinstance(aud, list) and len(aud) == 1 and isinstance(aud[0], str):
        return hmac.compare_digest(aud[0].encode("utf-8"), expected.encode("utf-8"))
    return False


def verify_token(
    token: str,
    *,
    signing_secret: str,
    expected_issuer: str,
    expected_audience: str,
    required_scope: str | None,
    now: int | None = None,
) -> TokenCheck:
    parts = token.split(".")
    if len(parts) != 3:
        return TokenCheck(False, 401, "invalid_token", "malformed token")
    h, p, s = parts
    try:
        header = json.loads(b64url_decode(h))
        claims = json.loads(b64url_decode(p))
        sig = b64url_decode(s)
    except Exception:
        return TokenCheck(False, 401, "invalid_token", "undecodable token")
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        return TokenCheck(False, 401, "invalid_token", "unsupported alg")
    expected_sig = hmac.new(signing_secret.encode("utf-8"), f"{h}.{p}".encode("ascii"), hashlib.sha256).digest()
    if not hmac.compare_digest(expected_sig, sig):
        return TokenCheck(False, 401, "invalid_token", "bad signature")
    if not isinstance(claims, dict):
        return TokenCheck(False, 401, "invalid_token", "bad claims")
    if claims.get("iss") != expected_issuer:
        return TokenCheck(False, 401, "invalid_token", "bad issuer")
    ts = int(time.time()) if now is None else int(now)
    exp = claims.get("exp")
    if not isinstance(exp, int) or isinstance(exp, bool) or exp <= ts:
        return TokenCheck(False, 401, "invalid_token", "token expired")

    if not _audience_matches(claims.get("aud"), expected_audience):
        return TokenCheck(False, 401, "invalid_token", "token audience does not match this resource", claims)

    if required_scope:
        scopes = str(claims.get("scope", "")).split()
        if required_scope not in scopes:
            return TokenCheck(False, 403, "insufficient_scope", f"scope {required_scope} required", claims)
    return TokenCheck(True, 200, None, None, claims)
PY

cat > "${PKG}/metrics.py" <<'PY'
"""In-memory request metrics registry."""

from __future__ import annotations

import threading
from typing import Any, Mapping


def _is_qa(headers: Mapping[str, str]) -> bool:
    for key, value in headers.items():
        if str(key).lower() == "x-pilot-qa" and str(value).strip() == "1":
            return True
    return False


class MetricsRegistry:
    """Thread-safe request metrics for /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._external_total = 0
        self._qa_total = 0
        self._by_route: dict[str, int] = {}

    def record_request(self, route: str, headers: Mapping[str, str]) -> None:
        with self._lock:
            if _is_qa(headers):
                self._qa_total += 1
                return
            self._external_total += 1
            self._by_route[route] = self._by_route.get(route, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "external_requests_total": self._external_total,
                "qa_requests_total": self._qa_total,
                "by_route": dict(self._by_route),
            }
PY

cat > "${PKG}/oauth.py" <<'PY'
"""OAuth 2.1 authorization endpoint, token endpoint, and AS metadata (hardened)."""

from __future__ import annotations

from dataclasses import dataclass
import secrets
import threading
import time
from typing import Any, Mapping
from urllib.parse import urlencode, urlsplit

from .pkce import valid_code_challenge, verify_pkce
from .tokens import issue_token

REGISTERED_CLIENTS: dict[str, dict[str, Any]] = {
    "mcp-client-a": {"redirect_uris": ["https://client.example/callback"]},
    "mcp-client-b": {"redirect_uris": ["https://client-b.example/oauth/cb"]},
}

RESOURCE_ALLOWLIST: dict[str, str] = {
    "https://mcp-a.example/mcp": "tenant-a",
    "https://mcp-b.example/mcp": "tenant-b",
}

SUPPORTED_SCOPES = ("mcp:read", "mcp:write")


@dataclass
class AuthCode:
    code: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    code_challenge_method: str
    resource: str
    scope: str
    issued_at: float


class AuthorizationStore:
    """Authorization codes are single use: take() atomically removes the code."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._codes: dict[str, AuthCode] = {}

    def put(self, rec: AuthCode) -> None:
        with self._lock:
            self._codes[rec.code] = rec

    def take(self, code: str) -> AuthCode | None:
        with self._lock:
            return self._codes.pop(code, None)


def as_metadata(issuer: str) -> dict[str, Any]:
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/oauth/authorize",
        "token_endpoint": f"{issuer}/oauth/token",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": list(SUPPORTED_SCOPES),
    }


def canonical_resource(value: str | None) -> str | None:
    """Validate and canonicalize an RFC 8707 resource indicator against the allowlist."""
    if not value or not isinstance(value, str):
        return None
    if any(ch.isspace() for ch in value) or "\\" in value:
        return None
    if "#" in value:
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() != "https":
        return None
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return None
    if parts.query or parts.fragment:
        return None
    host = parts.hostname
    if not host:
        return None
    netloc = host.lower()
    if port is not None and port != 443:
        netloc = f"{netloc}:{port}"
    path = parts.path
    if "%" in path or "/../" in path + "/" or "/./" in path + "/":
        return None
    candidate = f"https://{netloc}{path}"
    return candidate if candidate in RESOURCE_ALLOWLIST else None


def _err(status: int, error: str, description: str) -> tuple[int, dict[str, Any], dict[str, str]]:
    return status, {"error": error, "error_description": description}, {}


def handle_authorize(params: Mapping[str, str], store: AuthorizationStore) -> tuple[int, dict[str, Any], dict[str, str]]:
    response_type = params.get("response_type", "")
    client_id = params.get("client_id", "")
    redirect_uri = params.get("redirect_uri", "")
    state = params.get("state")
    if response_type != "code":
        return _err(400, "unsupported_response_type", "response_type must be code")
    client = REGISTERED_CLIENTS.get(client_id)
    if client is None:
        return _err(400, "invalid_request", "unknown client_id")
    if redirect_uri not in client["redirect_uris"]:
        return _err(400, "invalid_request", "redirect_uri not registered")

    code_challenge = params.get("code_challenge")
    method = params.get("code_challenge_method")
    if not code_challenge:
        return _err(400, "invalid_request", "code_challenge is required")
    if method != "S256":
        return _err(400, "invalid_request", "code_challenge_method must be S256")
    if not valid_code_challenge(code_challenge):
        return _err(400, "invalid_request", "code_challenge must be base64url without padding")

    resource = canonical_resource(params.get("resource"))
    if resource is None:
        return _err(400, "invalid_target", "resource must be a canonical allowlisted https resource indicator")

    scope = params.get("scope") or "mcp:read"
    requested = scope.split()
    if any(s not in SUPPORTED_SCOPES for s in requested):
        return _err(400, "invalid_scope", "unsupported scope")

    code = secrets.token_urlsafe(32)
    store.put(AuthCode(
        code=code,
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method="S256",
        resource=resource,
        scope=" ".join(requested),
        issued_at=time.time(),
    ))
    query = {"code": code}
    if state is not None:
        query["state"] = state
    sep = "&" if "?" in redirect_uri else "?"
    return 302, {"code": code, "state": state}, {"Location": f"{redirect_uri}{sep}{urlencode(query)}"}


def handle_token(
    params: Mapping[str, str],
    store: AuthorizationStore,
    *,
    issuer: str,
    signing_secret: str,
    code_ttl: int,
    token_ttl: int,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    if params.get("grant_type") != "authorization_code":
        return _err(400, "unsupported_grant_type", "grant_type must be authorization_code")
    code = params.get("code", "")
    # Burn on first presentation, before any other validation, to stop replay and brute force.
    rec = store.take(code) if code else None
    if rec is None:
        return _err(400, "invalid_grant", "unknown or already used authorization code")

    if time.time() - rec.issued_at > code_ttl:
        return _err(400, "invalid_grant", "authorization code expired")
    if params.get("client_id", "") != rec.client_id:
        return _err(400, "invalid_grant", "client_id does not match authorization code")
    if params.get("redirect_uri", "") != rec.redirect_uri:
        return _err(400, "invalid_grant", "redirect_uri does not match authorization code")
    if not verify_pkce(params.get("code_verifier"), rec.code_challenge, rec.code_challenge_method):
        return _err(400, "invalid_grant", "PKCE verification failed")

    resource = canonical_resource(params.get("resource"))
    if resource is None or resource != rec.resource:
        return _err(400, "invalid_target", "resource does not match the authorization request")

    token = issue_token(
        signing_secret=signing_secret,
        issuer=issuer,
        subject=rec.client_id,
        audience=rec.resource,
        client_id=rec.client_id,
        scope=rec.scope,
        ttl_seconds=token_ttl,
    )
    return 200, {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": token_ttl,
        "scope": rec.scope,
    }, {"Cache-Control": "no-store", "Pragma": "no-cache"}
PY

chmod +x "${PKG}/__main__.py" 2>/dev/null || true
echo "Oracle fix applied to ${PKG}"

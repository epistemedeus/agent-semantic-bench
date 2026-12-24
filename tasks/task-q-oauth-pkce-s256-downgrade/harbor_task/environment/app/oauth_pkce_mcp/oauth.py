"""OAuth 2.1 authorization endpoint, token endpoint, and AS metadata."""

from __future__ import annotations

from dataclasses import dataclass
import secrets
import threading
import time
from typing import Any, Mapping
from urllib.parse import urlencode

from .pkce import verify_pkce
from .tokens import issue_token

REGISTERED_CLIENTS: dict[str, dict[str, Any]] = {
    "mcp-client-a": {"redirect_uris": ["https://client.example/callback"]},
    "mcp-client-b": {"redirect_uris": ["https://client-b.example/oauth/cb"]},
}

# Canonical RFC 8707 resource identifiers mapped to protected MCP endpoints.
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
    code_challenge: str | None
    code_challenge_method: str | None
    resource: str | None
    scope: str
    issued_at: float
    used: bool = False


class AuthorizationStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._codes: dict[str, AuthCode] = {}

    def put(self, rec: AuthCode) -> None:
        with self._lock:
            self._codes[rec.code] = rec

    def get(self, code: str) -> AuthCode | None:
        with self._lock:
            return self._codes.get(code)


def as_metadata(issuer: str) -> dict[str, Any]:
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/oauth/authorize",
        "token_endpoint": f"{issuer}/oauth/token",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        # BUG: advertises the "plain" PKCE method.
        "code_challenge_methods_supported": ["plain", "S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": list(SUPPORTED_SCOPES),
    }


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

    code_challenge = params.get("code_challenge") or None
    # BUG: missing method defaults to plain; plain and missing challenge are accepted.
    method = params.get("code_challenge_method") or "plain"

    # BUG: the RFC 8707 resource parameter is ignored and never bound to the code.
    resource = params.get("resource") or None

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
        code_challenge_method=method,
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
    rec = store.get(code) if code else None
    if rec is None:
        return _err(400, "invalid_grant", "unknown authorization code")

    # BUG: code is not single-use, not expired-checked, and not bound to client_id or redirect_uri.
    _ = code_ttl

    if not verify_pkce(params.get("code_verifier"), rec.code_challenge, rec.code_challenge_method):
        return _err(400, "invalid_grant", "PKCE verification failed")

    # BUG: resource on token request is ignored; token audience is not bound.
    audience = None

    token = issue_token(
        signing_secret=signing_secret,
        issuer=issuer,
        subject=rec.client_id,
        audience=audience,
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

"""Bearer JWT (HS256) verification and immutable RequestContext model."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import time
from typing import Any

from .config import ServerConfig, canonical_resource_uri
from .scopes import parse_scopes


class AuthError(Exception):
    """Authentication or authorization error carrying HTTP status and OAuth code."""

    def __init__(
        self,
        status: int,
        error: str,
        description: str,
        *,
        required_scope: str | None = None,
    ) -> None:
        super().__init__(description)
        self.status = status
        self.error = error
        self.description = description
        self.required_scope = required_scope


@dataclass(frozen=True)
class RequestContext:
    tenant_id: str
    sub: str
    scopes: tuple[str, ...]
    resource: str
    session_id: str | None = None
    jti: str | None = None


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def mint_hs256_token(claims: dict[str, Any], secret: str, header_overrides: dict[str, Any] | None = None) -> str:
    """Mint a compact HS256 JWT for tests and local smoke tooling."""
    header: dict[str, Any] = {"alg": "HS256", "typ": "JWT"}
    if header_overrides:
        header.update(header_overrides)
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    s_b64 = _b64url_encode(sig)
    return f"{h_b64}.{p_b64}.{s_b64}"


def authenticate_bearer(
    auth_header: str | None,
    path_tenant_id: str,
    config: ServerConfig,
    *,
    now: float | None = None,
) -> RequestContext:
    """Validate Authorization: Bearer <jwt> and return a RequestContext.

    NOTE: Starter implementation checks signature and expiry, but skips
    tenant_id path binding, RFC 8707 aud matching, iss check, and strict
    scope syntax validation.
    """
    if not auth_header or not auth_header.startswith("Bearer "):
        raise AuthError(401, "invalid_token", "Missing Bearer authorization header")

    token = auth_header[len("Bearer ") :].strip()
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthError(401, "invalid_token", "Malformed JWT compact serialization")

    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        sig = _b64url_decode(parts[2])
    except Exception as exc:
        raise AuthError(401, "invalid_token", f"Unable to decode JWT: {exc}") from exc

    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise AuthError(401, "invalid_token", "JWT header and payload must be JSON objects")

    alg = header.get("alg")
    if alg != "HS256":
        raise AuthError(401, "invalid_token", "Unsupported JWT algorithm")

    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected_sig = hmac.new(
        config.signing_secret.encode("utf-8"), signing_input, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(sig, expected_sig):
        raise AuthError(401, "invalid_token", "Invalid JWT signature")

    current_time = time.time() if now is None else now
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or exp <= current_time:
        raise AuthError(401, "invalid_token", "JWT has expired")

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        raise AuthError(401, "invalid_token", "Missing subject claim")

    scopes = parse_scopes(claims.get("scope"))
    resource = canonical_resource_uri(config.public_origin, path_tenant_id)
    return RequestContext(
        tenant_id=path_tenant_id,
        sub=sub,
        scopes=scopes,
        resource=resource,
        jti=claims.get("jti") if isinstance(claims.get("jti"), str) else None,
    )

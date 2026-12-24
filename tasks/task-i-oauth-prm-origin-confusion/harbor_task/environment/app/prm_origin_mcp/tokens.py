"""Self-contained HMAC-SHA256 bearer token issuance and RFC 8707 verification."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import urlsplit


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def issue_token(
    *,
    signing_secret: str,
    issuer: str,
    subject: str,
    audience: str | list[str],
    tenant_id: str,
    scope: str = "mcp:read mcp:write",
    ttl_seconds: int = 3600,
    now: int | None = None,
) -> str:
    """Issue an HS256 JWT-format bearer token."""
    ts = int(time.time()) if now is None else int(now)
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "tenant_id": tenant_id,
        "scope": scope,
        "iat": ts,
        "exp": ts + ttl_seconds,
    }
    h_seg = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p_seg = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_seg}.{p_seg}.{_b64url_encode(sig)}"


@dataclass(frozen=True)
class TokenVerificationResult:
    ok: bool
    status_code: int
    error: str | None = None
    error_description: str | None = None
    claims: dict[str, Any] | None = None


def verify_bearer_token(
    *,
    token: str,
    signing_secret: str,
    expected_issuer: str,
    expected_resource: str,
    expected_tenant: str,
    required_scope: str | None = None,
    now: int | None = None,
) -> TokenVerificationResult:
    """Verify HS256 signature, issuer, expiry, and RFC 8707 audience."""
    parts = token.split(".")
    if len(parts) != 3:
        return TokenVerificationResult(False, 401, "invalid_token", "Malformed bearer token")

    h_seg, p_seg, s_seg = parts
    try:
        header = json.loads(_b64url_decode(h_seg).decode("utf-8"))
        payload = json.loads(_b64url_decode(p_seg).decode("utf-8"))
        sig = _b64url_decode(s_seg)
    except Exception:
        return TokenVerificationResult(False, 401, "invalid_token", "Token decoding failed")

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        return TokenVerificationResult(False, 401, "invalid_token", "Unsupported token algorithm")

    signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    expected_sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected_sig):
        return TokenVerificationResult(False, 401, "invalid_token", "Signature verification failed")

    ts = int(time.time()) if now is None else int(now)
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or int(exp) <= ts:
        return TokenVerificationResult(False, 401, "invalid_token", "Token has expired")

    if payload.get("iss") != expected_issuer:
        return TokenVerificationResult(False, 401, "invalid_token", "Token issuer mismatch")

    aud_raw = payload.get("aud")
    if isinstance(aud_raw, str):
        aud_list = [aud_raw]
    elif isinstance(aud_raw, list) and all(isinstance(x, str) for x in aud_raw):
        aud_list = aud_raw
    else:
        return TokenVerificationResult(False, 403, "invalid_token", "Missing audience claim")

    # BUG: Prefix/origin-only audience check! Allows cross-tenant replay
    # (alpha -> beta on same origin) and prefix-collision replay (alpha -> alpha-admin).
    exp_parts = urlsplit(expected_resource)
    exp_origin = f"{exp_parts.scheme}://{exp_parts.netloc}"
    matched = any(
        a.startswith(exp_origin) or expected_resource.startswith(a)
        for a in aud_list
    )
    if not matched:
        return TokenVerificationResult(False, 403, "invalid_token", "Audience mismatch")

    if required_scope:
        scopes = set(str(payload.get("scope", "")).split())
        if required_scope not in scopes:
            return TokenVerificationResult(False, 403, "insufficient_scope", f"Missing scope {required_scope}")

    return TokenVerificationResult(True, 200, claims=payload)

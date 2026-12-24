"""HMAC-SHA256 bearer access token issuance and verification."""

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
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def issue_token(
    *,
    signing_secret: str,
    issuer: str,
    subject: str,
    audience: str | None,
    client_id: str,
    scope: str,
    ttl_seconds: int = 3600,
    now: int | None = None,
) -> str:
    ts = int(time.time()) if now is None else int(now)
    header = {"alg": "HS256", "typ": "at+jwt"}
    payload: dict[str, Any] = {
        "iss": issuer,
        "sub": subject,
        "client_id": client_id,
        "scope": scope,
        "iat": ts,
        "exp": ts + ttl_seconds,
    }
    # BUG: when no resource was bound the token is minted with a wildcard audience.
    payload["aud"] = audience if audience else "*"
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
    if not isinstance(exp, int) or exp <= ts:
        return TokenCheck(False, 401, "invalid_token", "token expired")

    # BUG: audience is not bound to the target resource; wildcard or missing aud is accepted.
    _ = expected_audience

    if required_scope:
        scopes = str(claims.get("scope", "")).split()
        if required_scope not in scopes:
            return TokenCheck(False, 403, "insufficient_scope", f"scope {required_scope} required", claims)
    return TokenCheck(True, 200, None, None, claims)

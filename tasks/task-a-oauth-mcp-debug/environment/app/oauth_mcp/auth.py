"""OAuth 2.1 token issuance and bearer token verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from .dcr import RegisteredClient
from .prm import canonicalize_resource_uri
from .scopes import has_scope, validate_scope_string


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


@dataclass
class TokenClaims:
    sub: str
    iss: str
    aud: str
    scopes: list[str]
    exp: int


class TokenService:
    """Issues and verifies HMAC-SHA256 signed OAuth 2.1 access tokens."""

    def __init__(self, issuer: str, resource_uri: str, signing_key: bytes) -> None:
        self.issuer = issuer.rstrip("/")
        self.resource_uri = canonicalize_resource_uri(resource_uri)
        self._signing_key = signing_key

    def _sign(self, payload_b64: str) -> str:
        sig = hmac.new(self._signing_key, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return _b64url_encode(sig)

    def issue_token(
        self,
        client: RegisteredClient,
        requested_resource: str,
        requested_scope: str | None,
        ttl_seconds: int = 3600,
    ) -> dict[str, object]:
        if not isinstance(requested_resource, str) or not requested_resource.strip():
            raise ValueError("invalid_target: resource parameter is required")
        canonical_target = canonicalize_resource_uri(requested_resource)
        if canonical_target != self.resource_uri:
            raise ValueError("invalid_target: requested resource does not match server")

        if requested_scope is None:
            scopes = list(client.scopes)
        else:
            scopes = validate_scope_string(requested_scope)
            for s in scopes:
                if not has_scope(client.scopes, s):
                    raise ValueError(f"invalid_scope: client not authorized for {s!r}")

        now = int(time.time())
        claims = {
            "sub": client.client_id,
            "iss": self.issuer,
            "aud": canonical_target,
            "scope": " ".join(scopes),
            "iat": now,
            "exp": now + ttl_seconds,
        }
        payload_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
        sig_b64 = self._sign(payload_b64)
        token = f"{payload_b64}.{sig_b64}"
        return {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": ttl_seconds,
            "scope": " ".join(scopes),
            "resource": canonical_target,
        }

    def verify_bearer(self, auth_header: str | None) -> TokenClaims:
        if not auth_header or not auth_header.startswith("Bearer "):
            raise PermissionError("missing bearer token")
        raw_token = auth_header[len("Bearer "):].strip()
        parts = raw_token.split(".")
        if len(parts) != 2:
            raise PermissionError("malformed token")
        payload_b64, sig_b64 = parts
        expected_sig = self._sign(payload_b64)
        if not hmac.compare_digest(expected_sig, sig_b64):
            raise PermissionError("invalid token signature")
        try:
            claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except Exception as exc:
            raise PermissionError("invalid token payload") from exc

        if claims.get("iss") != self.issuer:
            raise PermissionError("issuer mismatch")
        if int(claims.get("exp", 0)) < int(time.time()):
            raise PermissionError("token expired")

        aud = claims.get("aud", "")
        try:
            canonical_aud = canonicalize_resource_uri(aud)
        except ValueError as exc:
            raise PermissionError("invalid audience") from exc
        if canonical_aud.rstrip("/") != self.resource_uri.rstrip("/"):
            raise PermissionError("audience mismatch")

        scope_str = claims.get("scope", "")
        scopes = [s for s in scope_str.split() if s]
        return TokenClaims(
            sub=str(claims.get("sub", "")),
            iss=str(claims["iss"]),
            aud=canonical_aud,
            scopes=scopes,
            exp=int(claims["exp"]),
        )

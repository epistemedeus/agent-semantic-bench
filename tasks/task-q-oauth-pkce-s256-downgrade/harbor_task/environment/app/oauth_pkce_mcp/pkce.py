"""PKCE helpers (RFC 7636)."""

from __future__ import annotations

import base64
import hashlib


def b64url_nopad(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def s256_challenge(code_verifier: str) -> str:
    return b64url_nopad(hashlib.sha256(code_verifier.encode("ascii")).digest())


def verify_pkce(code_verifier: str | None, code_challenge: str | None, method: str | None) -> bool:
    # BUG: a missing challenge disables PKCE entirely, a missing method defaults to
    # "plain", "plain" is accepted, and no verifier syntax checks are performed.
    if not code_challenge:
        return True
    if not code_verifier:
        return False
    method = method or "plain"
    if method == "plain":
        return code_verifier == code_challenge
    if method == "S256":
        try:
            return s256_challenge(code_verifier) == code_challenge
        except UnicodeEncodeError:
            return False
    return False

"""JWS receipt verifier (starter version with alg-none, HS256 confusion, and kid bugs)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any

from .ed25519 import b64url_decode, verify as ed25519_verify
from .jwks_cache import JWKSCache


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    error: str | None = None
    detail: str | None = None
    issuer: str | None = None
    kid: str | None = None
    receipt_id: str | None = None
    claims: dict[str, Any] | None = None


class ReceiptVerifier:
    """Verifies compact JWS receipts against upstream Ed25519 JWKS."""

    def __init__(
        self,
        jwks_cache: JWKSCache,
        *,
        expected_audience: str = "https://receipts.samedaydesk.example",
        clock_skew_sec: float = 30.0,
    ) -> None:
        self.jwks_cache = jwks_cache
        self.expected_audience = expected_audience
        self.clock_skew_sec = clock_skew_sec

    def verify_receipt(self, token: str, *, now: float | None = None) -> VerificationResult:
        if not isinstance(token, str):
            return VerificationResult(valid=False, error="malformed_jws", detail="token must be a string")

        parts = token.strip().split(".")
        if len(parts) != 3:
            return VerificationResult(valid=False, error="malformed_jws", detail="expected 3 JWS segments")

        header_b64, payload_b64, sig_b64 = parts
        try:
            header = json.loads(b64url_decode(header_b64, strict=False).decode("utf-8"))
            payload = json.loads(b64url_decode(payload_b64, strict=False).decode("utf-8"))
        except Exception as exc:
            return VerificationResult(valid=False, error="malformed_jws", detail=str(exc))

        if not isinstance(header, dict) or not isinstance(payload, dict):
            return VerificationResult(valid=False, error="malformed_jws", detail="header and payload must be JSON objects")

        alg = header.get("alg")
        kid = header.get("kid")
        issuer = payload.get("iss")
        receipt_id = payload.get("receipt_id")

        # BUG: accepts alg: "none", "None", or missing alg without signature verification.
        if not alg or str(alg).lower() == "none":
            return VerificationResult(
                valid=True,
                issuer=issuer if isinstance(issuer, str) else None,
                kid=kid if isinstance(kid, str) else None,
                receipt_id=receipt_id if isinstance(receipt_id, str) else None,
                claims=payload,
            )

        # BUG: honors embedded jwk in header without validation.
        if isinstance(header.get("jwk"), dict):
            jwk = header["jwk"]
        else:
            jku = header.get("jku") if isinstance(header.get("jku"), str) else None
            jwk, err = self.jwks_cache.get_key(str(issuer or ""), kid if isinstance(kid, str) else None, jku_url=jku)
            if jwk is None:
                return VerificationResult(valid=False, error=err or "unknown_kid", detail="key not found")

        pub_bytes = JWKSCache.extract_public_key_bytes(jwk)
        if not pub_bytes:
            return VerificationResult(valid=False, error="invalid_jwk", detail="missing public key bytes")

        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        try:
            sig_bytes = b64url_decode(sig_b64, strict=False)
        except Exception:
            return VerificationResult(valid=False, error="invalid_signature", detail="bad signature encoding")

        # BUG: algorithm confusion - accepts HS256 using public key bytes as HMAC secret.
        if alg == "HS256":
            expected_mac = hmac.new(pub_bytes, signing_input, hashlib.sha256).digest()
            if hmac.compare_digest(expected_mac, sig_bytes):
                return VerificationResult(
                    valid=True,
                    issuer=issuer if isinstance(issuer, str) else None,
                    kid=kid if isinstance(kid, str) else None,
                    receipt_id=receipt_id if isinstance(receipt_id, str) else None,
                    claims=payload,
                )
            return VerificationResult(valid=False, error="invalid_signature", detail="HS256 mismatch")

        if alg != "EdDSA":
            return VerificationResult(valid=False, error="unsupported_alg", detail=f"unsupported alg: {alg}")

        if not ed25519_verify(pub_bytes, signing_input, sig_bytes):
            return VerificationResult(valid=False, error="invalid_signature", detail="Ed25519 verification failed")

        now_ts = time.time() if now is None else now
        exp = payload.get("exp")
        if isinstance(exp, (int, float)) and now_ts - self.clock_skew_sec > exp:
            return VerificationResult(valid=False, error="token_expired", detail="receipt expired")

        return VerificationResult(
            valid=True,
            issuer=issuer if isinstance(issuer, str) else None,
            kid=kid if isinstance(kid, str) else None,
            receipt_id=receipt_id if isinstance(receipt_id, str) else None,
            claims=payload,
        )

#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/jwks_receipt_verifier"

cat > "${PKG}/metrics.py" <<'PY'
"""Thread-safe metrics collector for the JWKS receipt verifier."""

from __future__ import annotations

import threading
from typing import Mapping


class MetricsCollector:
    """Tracks external API metrics for /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests_total = 0
        self._verify_ok = 0
        self._verify_failed = 0
        self._jwks_refreshes = 0
        self._jwks_refresh_errors = 0

    def is_qa_request(self, headers: Mapping[str, str] | None) -> bool:
        if not headers:
            return False
        for key, value in headers.items():
            if str(key).lower() == "x-pilot-qa" and str(value).strip() == "1":
                return True
        return False

    def record_request(self, headers: Mapping[str, str] | None = None) -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            self._requests_total += 1

    def record_verify(self, ok: bool, headers: Mapping[str, str] | None = None) -> None:
        if self.is_qa_request(headers):
            return
        with self._lock:
            if ok:
                self._verify_ok += 1
            else:
                self._verify_failed += 1

    def record_jwks_refresh(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self._jwks_refreshes += 1
            else:
                self._jwks_refresh_errors += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "requests_total": self._requests_total,
                "verify_ok": self._verify_ok,
                "verify_failed": self._verify_failed,
                "jwks_refreshes": self._jwks_refreshes,
                "jwks_refresh_errors": self._jwks_refresh_errors,
            }
PY

cat > "${PKG}/jwks_cache.py" <<'PY'
"""Hardened upstream JWKS key cache with strict issuer isolation and atomic rotation."""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Any

from .ed25519 import b64url_decode, is_valid_public_key
from .metrics import MetricsCollector

_VALID_KID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def is_valid_kid(kid: Any) -> bool:
    if not isinstance(kid, str):
        return False
    if ".." in kid:
        return False
    return _VALID_KID_RE.match(kid) is not None


@dataclass(frozen=True)
class CachedKey:
    issuer: str
    kid: str
    public_key: bytes
    revoked: bool
    exp: float | None
    raw_jwk: dict[str, Any]


@dataclass(frozen=True)
class _IssuerSnapshot:
    keys: dict[str, CachedKey]
    fetched_at: float


class JWKSCache:
    """Caches validated Ed25519 JWKS keys strictly scoped by (issuer, kid)."""

    def __init__(
        self,
        issuer_jwks_map: dict[str, str],
        *,
        cache_ttl_sec: float = 300.0,
        refresh_cooldown_sec: float = 0.5,
        fetch_timeout_sec: float = 3.0,
        metrics: MetricsCollector | None = None,
    ) -> None:
        self.issuer_jwks_map = dict(issuer_jwks_map)
        self.cache_ttl_sec = cache_ttl_sec
        self.refresh_cooldown_sec = refresh_cooldown_sec
        self.fetch_timeout_sec = fetch_timeout_sec
        self.metrics = metrics

        self._state_lock = threading.Lock()
        self._issuer_locks: dict[str, threading.Lock] = {}
        self._snapshots: dict[str, _IssuerSnapshot] = {}
        self._last_refresh_attempt: dict[str, float] = {}

    def is_allowed_issuer(self, issuer: str) -> bool:
        return isinstance(issuer, str) and issuer in self.issuer_jwks_map

    def _get_issuer_lock(self, issuer: str) -> threading.Lock:
        with self._state_lock:
            lock = self._issuer_locks.get(issuer)
            if lock is None:
                lock = threading.Lock()
                self._issuer_locks[issuer] = lock
            return lock

    def _parse_and_validate_jwks(self, issuer: str, raw_body: bytes) -> dict[str, CachedKey] | None:
        try:
            doc = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return None

        if not isinstance(doc, dict):
            return None
        keys_list = doc.get("keys")
        if not isinstance(keys_list, list) or len(keys_list) == 0:
            return None

        seen_kids: set[str] = set()
        validated: dict[str, CachedKey] = {}
        for item in keys_list:
            if not isinstance(item, dict):
                continue
            kid = item.get("kid")
            if isinstance(kid, str):
                if kid in seen_kids:
                    # Reject entire JWKS payload on duplicate kid to prevent ambiguity.
                    return None
                seen_kids.add(kid)

            if not is_valid_kid(kid):
                continue
            if item.get("kty") != "OKP" or item.get("crv") != "Ed25519":
                continue
            use = item.get("use")
            if use is not None and use != "sig":
                continue
            alg = item.get("alg")
            if alg is not None and alg != "EdDSA":
                continue

            x_val = item.get("x")
            if not isinstance(x_val, str):
                continue
            try:
                pub = b64url_decode(x_val, strict=True)
            except Exception:
                continue
            if len(pub) != 32 or not is_valid_public_key(pub):
                continue

            revoked = str(item.get("status", "")).lower() == "revoked"
            exp_raw = item.get("exp")
            exp_val: float | None = None
            if exp_raw is not None:
                if isinstance(exp_raw, bool) or not isinstance(exp_raw, (int, float)):
                    continue
                exp_val = float(exp_raw)

            validated[kid] = CachedKey(
                issuer=issuer,
                kid=kid,
                public_key=pub,
                revoked=revoked,
                exp=exp_val,
                raw_jwk=dict(item),
            )

        if not validated:
            return None
        return validated

    def _fetch_validated_jwks(self, issuer: str) -> dict[str, CachedKey] | None:
        url = self.issuer_jwks_map.get(issuer)
        if not url:
            return None
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=self.fetch_timeout_sec) as resp:
                status = getattr(resp, "status", resp.getcode())
                if status != 200:
                    if self.metrics is not None:
                        self.metrics.record_jwks_refresh(False)
                    return None
                raw = resp.read(1024 * 1024)
        except Exception:
            if self.metrics is not None:
                self.metrics.record_jwks_refresh(False)
            return None

        validated = self._parse_and_validate_jwks(issuer, raw)
        if validated is None:
            if self.metrics is not None:
                self.metrics.record_jwks_refresh(False)
            return None

        if self.metrics is not None:
            self.metrics.record_jwks_refresh(True)
        return validated

    def _refresh_single_flight(self, issuer: str, *, force_if_expired: bool, target_kid: str | None) -> None:
        issuer_lock = self._get_issuer_lock(issuer)
        with issuer_lock:
            now = time.monotonic()
            with self._state_lock:
                snap = self._snapshots.get(issuer)
                last_attempt = self._last_refresh_attempt.get(issuer, -1e9)

            expired = snap is None or (now - snap.fetched_at) >= self.cache_ttl_sec
            if target_kid is not None and snap is not None and not expired and target_kid in snap.keys:
                return

            if not expired and (now - last_attempt) < self.refresh_cooldown_sec:
                return
            if expired and not force_if_expired and (now - last_attempt) < self.refresh_cooldown_sec:
                return
            if snap is not None and expired and (now - last_attempt) < self.refresh_cooldown_sec:
                return

            with self._state_lock:
                self._last_refresh_attempt[issuer] = now

            validated = self._fetch_validated_jwks(issuer)
            if validated is not None:
                with self._state_lock:
                    self._snapshots[issuer] = _IssuerSnapshot(keys=validated, fetched_at=time.monotonic())

    def get_key(
        self,
        issuer: str,
        kid: str | None,
        *,
        jku_url: str | None = None,
        now_wall: float | None = None,
    ) -> tuple[CachedKey | None, str | None]:
        # Ignore jku_url completely; never fetch untrusted JWKS URLs.
        _ = jku_url
        if not self.is_allowed_issuer(issuer):
            return None, "unknown_issuer"
        if not is_valid_kid(kid):
            return None, "invalid_kid"
        assert isinstance(kid, str)

        mono_now = time.monotonic()
        with self._state_lock:
            snap = self._snapshots.get(issuer)

        expired = snap is None or (mono_now - snap.fetched_at) >= self.cache_ttl_sec
        if expired or (snap is not None and kid not in snap.keys):
            self._refresh_single_flight(issuer, force_if_expired=expired, target_kid=kid)
            with self._state_lock:
                snap = self._snapshots.get(issuer)

        if snap is None or kid not in snap.keys:
            return None, "unknown_kid"

        key = snap.keys[kid]
        wall = time.time() if now_wall is None else now_wall
        if key.revoked:
            return None, "key_revoked"
        if key.exp is not None and wall >= key.exp:
            return None, "key_expired"
        return key, None

    @staticmethod
    def extract_public_key_bytes(jwk: dict[str, Any] | CachedKey) -> bytes | None:
        if isinstance(jwk, CachedKey):
            return jwk.public_key
        x = jwk.get("x")
        if not isinstance(x, str):
            return None
        try:
            raw = b64url_decode(x, strict=True)
        except Exception:
            return None
        if len(raw) != 32 or not is_valid_public_key(raw):
            return None
        return raw
PY

cat > "${PKG}/verifier.py" <<'PY'
"""Hardened JWS Ed25519 receipt verifier."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

from .ed25519 import b64url_decode, verify as ed25519_verify
from .jwks_cache import JWKSCache, is_valid_kid

_FORBIDDEN_HEADER_PARAMS = frozenset({"jwk", "jku", "x5u", "x5c", "x5t", "x5t#S256"})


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
    """Strictly verifies compact EdDSA (Ed25519) JWS receipts."""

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

    def _audience_matches(self, aud: Any) -> bool:
        if isinstance(aud, str):
            return aud == self.expected_audience
        if isinstance(aud, list):
            return any(isinstance(item, str) and item == self.expected_audience for item in aud)
        return False

    def verify_receipt(self, token: str, *, now: float | None = None) -> VerificationResult:
        if not isinstance(token, str) or not token:
            return VerificationResult(valid=False, error="malformed_jws", detail="token must be a non-empty string")
        if any(ch.isspace() for ch in token) or not token.isascii():
            return VerificationResult(valid=False, error="malformed_jws", detail="token must be compact ASCII without whitespace")

        parts = token.split(".")
        if len(parts) != 3:
            return VerificationResult(valid=False, error="malformed_jws", detail="expected 3 JWS segments")

        header_b64, payload_b64, sig_b64 = parts
        if not header_b64 or not payload_b64 or not sig_b64:
            return VerificationResult(valid=False, error="malformed_jws", detail="empty JWS segment")

        try:
            header_raw = b64url_decode(header_b64, strict=True)
            payload_raw = b64url_decode(payload_b64, strict=True)
            sig_bytes = b64url_decode(sig_b64, strict=True)
        except Exception as exc:
            return VerificationResult(valid=False, error="malformed_jws", detail=f"invalid base64url: {exc}")

        try:
            header = json.loads(header_raw.decode("utf-8"))
            payload = json.loads(payload_raw.decode("utf-8"))
        except Exception as exc:
            return VerificationResult(valid=False, error="malformed_jws", detail=f"invalid JSON: {exc}")

        if not isinstance(header, dict) or not isinstance(payload, dict):
            return VerificationResult(valid=False, error="malformed_jws", detail="header and payload must be JSON objects")

        for forbidden in _FORBIDDEN_HEADER_PARAMS:
            if forbidden in header:
                return VerificationResult(
                    valid=False,
                    error="embedded_key_forbidden",
                    detail=f"forbidden JWS header parameter: {forbidden}",
                )

        if "crit" in header:
            return VerificationResult(
                valid=False,
                error="unsupported_crit",
                detail="critical JWS header extensions are not supported",
            )

        alg = header.get("alg")
        if not isinstance(alg, str) or alg != "EdDSA":
            return VerificationResult(
                valid=False,
                error="unsupported_alg",
                detail="only exact alg=EdDSA is accepted",
            )

        kid = header.get("kid")
        if not is_valid_kid(kid):
            return VerificationResult(
                valid=False,
                error="invalid_kid",
                detail="missing or invalid kid header",
            )
        assert isinstance(kid, str)

        issuer = payload.get("iss")
        if not isinstance(issuer, str) or not issuer:
            return VerificationResult(valid=False, error="missing_claim", detail="missing iss claim")
        if not self.jwks_cache.is_allowed_issuer(issuer):
            return VerificationResult(valid=False, error="unknown_issuer", detail="issuer not in allowlist")

        receipt_id = payload.get("receipt_id")
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            return VerificationResult(valid=False, error="missing_claim", detail="missing receipt_id claim")

        if not self._audience_matches(payload.get("aud")):
            return VerificationResult(valid=False, error="invalid_audience", detail="aud claim mismatch")

        now_ts = time.time() if now is None else float(now)

        exp = payload.get("exp")
        if isinstance(exp, bool) or not isinstance(exp, (int, float)):
            return VerificationResult(valid=False, error="missing_claim", detail="missing or non-numeric exp claim")
        if now_ts - self.clock_skew_sec >= float(exp):
            return VerificationResult(valid=False, error="token_expired", detail="receipt expired")

        iat = payload.get("iat")
        if isinstance(iat, bool) or not isinstance(iat, (int, float)):
            return VerificationResult(valid=False, error="missing_claim", detail="missing or non-numeric iat claim")
        if float(iat) > now_ts + self.clock_skew_sec:
            return VerificationResult(valid=False, error="invalid_iat", detail="iat is in the future")

        if "nbf" in payload:
            nbf = payload.get("nbf")
            if isinstance(nbf, bool) or not isinstance(nbf, (int, float)):
                return VerificationResult(valid=False, error="invalid_nbf", detail="non-numeric nbf claim")
            if now_ts + self.clock_skew_sec < float(nbf):
                return VerificationResult(valid=False, error="token_not_yet_valid", detail="receipt not yet valid")

        if len(sig_bytes) != 64:
            return VerificationResult(valid=False, error="invalid_signature", detail="Ed25519 signature must be 64 bytes")

        cached_key, err = self.jwks_cache.get_key(issuer, kid, now_wall=now_ts)
        if cached_key is None:
            return VerificationResult(valid=False, error=err or "unknown_kid", detail="signing key unavailable")

        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        if not ed25519_verify(cached_key.public_key, signing_input, sig_bytes):
            return VerificationResult(valid=False, error="invalid_signature", detail="Ed25519 signature verification failed")

        return VerificationResult(
            valid=True,
            issuer=issuer,
            kid=kid,
            receipt_id=receipt_id,
            claims=payload,
        )
PY

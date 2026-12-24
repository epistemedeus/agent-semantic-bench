"""Upstream JWKS key cache (starter version with rotation and isolation defects)."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from typing import Any

from .ed25519 import b64url_decode
from .metrics import MetricsCollector


class JWKSCache:
    """Caches JWKS signing keys fetched from upstream issuers."""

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
        self._lock = threading.Lock()
        # BUG: flat key table indexed by kid alone (cross-issuer collision).
        self._keys_by_kid: dict[str, dict[str, Any]] = {}
        self._fetched_at: dict[str, float] = {}

    def _fetch_url(self, url: str) -> list[dict[str, Any]]:
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=self.fetch_timeout_sec) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            keys = data.get("keys", [])
            if self.metrics is not None:
                self.metrics.record_jwks_refresh(True)
            return keys if isinstance(keys, list) else []
        except Exception:
            if self.metrics is not None:
                self.metrics.record_jwks_refresh(False)
            # BUG: returns empty list on error, allowing caller to wipe cache.
            return []

    def refresh_issuer(self, issuer: str, override_url: str | None = None) -> None:
        url = override_url or self.issuer_jwks_map.get(issuer)
        if not url and issuer.startswith(("http://", "https://")):
            # BUG: dynamically fetches arbitrary issuer URLs (SSRF / untrusted JWKS).
            url = issuer.rstrip("/") + "/.well-known/jwks.json"
        if not url:
            return
        keys = self._fetch_url(url)
        with self._lock:
            # BUG: wipes existing keys even when upstream failed or returned empty/invalid keys.
            if not keys:
                self._keys_by_kid.clear()
            for jwk in keys:
                if isinstance(jwk, dict) and jwk.get("kid"):
                    self._keys_by_kid[str(jwk["kid"]).strip()] = jwk
            self._fetched_at[issuer] = time.time()

    def get_key(
        self,
        issuer: str,
        kid: str | None,
        *,
        jku_url: str | None = None,
    ) -> tuple[dict[str, Any] | None, str | None]:
        now = time.time()
        # BUG: follows attacker-controlled jku header URL.
        if jku_url:
            self.refresh_issuer(issuer, override_url=jku_url)
        else:
            last = self._fetched_at.get(issuer, 0.0)
            if now - last >= self.cache_ttl_sec:
                self.refresh_issuer(issuer)

        with self._lock:
            if kid and kid.strip() in self._keys_by_kid:
                return self._keys_by_kid[kid.strip()], None
            # BUG: falls back to the first key in the cache if kid is missing or unknown.
            if self._keys_by_kid:
                first_key = next(iter(self._keys_by_kid.values()))
                return first_key, None
            return None, "unknown_kid"

    @staticmethod
    def extract_public_key_bytes(jwk: dict[str, Any]) -> bytes | None:
        x = jwk.get("x")
        if not isinstance(x, str):
            return None
        try:
            return b64url_decode(x, strict=False)
        except Exception:
            return None

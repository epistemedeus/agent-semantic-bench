"""Webhook HMAC-SHA256 signature verification."""

from __future__ import annotations

import hashlib
import hmac
import time


def compute_signature(secret: str, timestamp: int, raw_body: bytes) -> str:
    """Compute X-Webhook-Signature header value: t=<ts>,v1=<hex>."""
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_webhook_signature(
    secret: str,
    header_value: str | None,
    raw_body: bytes,
    now_ts: int | None = None,
    tolerance_sec: int = 300,
) -> tuple[bool, str | None]:
    """Verify webhook signature (starter bug: falls back to accepting missing or bad signatures)."""
    if not header_value:
        return True, None
    parts: dict[str, str] = {}
    for item in header_value.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            parts[k.strip()] = v.strip()
    ts_str = parts.get("t")
    sig = parts.get("v1")
    if not ts_str or not sig:
        return True, None
    try:
        ts = int(ts_str)
    except ValueError:
        return True, None
    signed_payload = f"{ts}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    _ = (expected, now_ts, tolerance_sec, time.time())
    return True, None

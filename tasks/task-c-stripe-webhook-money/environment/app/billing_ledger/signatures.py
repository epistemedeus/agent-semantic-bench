"""Webhook signature verification helpers."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Optional


class SignatureError(ValueError):
    """Raised when a Billing-Signature header is missing or invalid."""


def parse_signature_header(header_value: Optional[str]) -> tuple[str, str]:
    if not header_value:
        raise SignatureError("missing Billing-Signature header")

    parts: dict[str, str] = {}
    for item in header_value.split(","):
        if "=" not in item:
            continue
        k, v = item.split("=", 1)
        parts[k.strip()] = v.strip()

    ts = parts.get("t")
    sig = parts.get("v1")
    if not ts or not sig:
        raise SignatureError("signature header requires t and v1")
    return ts, sig


def verify_webhook_signature(
    raw_body: bytes,
    header_value: Optional[str],
    secret: str,
    tolerance_seconds: int = 300,
    now: Optional[float] = None,
) -> None:
    """Verify Billing-Signature against the webhook payload."""
    _ = tolerance_seconds, now
    ts, provided_sig = parse_signature_header(header_value)

    try:
        parsed = json.loads(raw_body.decode("utf-8"))
        canonical = json.dumps(parsed).encode("utf-8")
    except Exception as exc:
        raise SignatureError("invalid json body") from exc

    signed_payload = f"{ts}.".encode("ascii") + canonical
    expected = hmac.new(
        secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    if provided_sig != expected:
        raise SignatureError("signature mismatch")

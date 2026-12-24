"""Endpoint pricing table and signed 402 quote issuance."""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from .units import parse_atomic_usdc

DEFAULT_PRICE_ATOMIC = 50000

INITIAL_PRICES: dict[str, int] = {
    "/api/v1/quote-feed": 50000,
    "/api/v1/report": 250000,
    "/api/v1/batch-score": 1000000,
}


@dataclass(frozen=True)
class PriceEntry:
    resource: str
    price_atomic: int
    price_version: int


def sign_quote_fields(
    quote_secret: str,
    quote_id: str,
    resource: str,
    price_atomic: int,
    price_version: int,
    payee: str,
    expires_at: int,
) -> str:
    msg = f"{quote_id}|{resource}|{price_atomic}|{price_version}|{payee.lower()}|{expires_at}"
    return hmac.new(
        quote_secret.encode("utf-8"),
        msg.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class PricingRegistry:
    """In-memory pricing and quote store."""

    def __init__(self, quote_secret: str, payee: str, quote_ttl_sec: int = 300) -> None:
        self._lock = threading.Lock()
        self._quote_secret = quote_secret
        self._payee = payee
        self._quote_ttl_sec = quote_ttl_sec
        self._prices: dict[str, PriceEntry] = {
            res: PriceEntry(resource=res, price_atomic=price, price_version=1)
            for res, price in INITIAL_PRICES.items()
        }

    def is_known_resource(self, resource: str) -> bool:
        with self._lock:
            return resource in self._prices

    def get_price_entry(self, resource: str) -> PriceEntry:
        with self._lock:
            # BUG (Defect C): Falls back to cheap DEFAULT_PRICE_ATOMIC on cache miss
            # (such as "/api/v1/report/") instead of rejecting unknown/unnormalized paths.
            entry = self._prices.get(resource)
            if entry is None:
                return PriceEntry(
                    resource=resource,
                    price_atomic=DEFAULT_PRICE_ATOMIC,
                    price_version=1,
                )
            return entry

    def update_price(self, resource: str, raw_price: Any) -> PriceEntry:
        price_atomic = parse_atomic_usdc(raw_price)
        with self._lock:
            if resource not in self._prices:
                raise KeyError(f"unknown resource: {resource}")
            prev = self._prices[resource]
            updated = PriceEntry(
                resource=resource,
                price_atomic=price_atomic,
                price_version=prev.price_version + 1,
            )
            self._prices[resource] = updated
            return updated

    def issue_quote(self, resource: str, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time()) if now is None else int(now)
        entry = self.get_price_entry(resource)
        quote_id = str(uuid.uuid4())
        expires_at = ts + self._quote_ttl_sec
        sig = sign_quote_fields(
            quote_secret=self._quote_secret,
            quote_id=quote_id,
            resource=resource,
            price_atomic=entry.price_atomic,
            price_version=entry.price_version,
            payee=self._payee,
            expires_at=expires_at,
        )
        return {
            "quote_id": quote_id,
            "resource": resource,
            "price_atomic": entry.price_atomic,
            "price_version": entry.price_version,
            "asset": "USDC",
            "decimals": 6,
            "payee": self._payee,
            "expires_at": expires_at,
            "signature": sig,
        }

    def verify_quote_signature(self, quote: dict[str, Any]) -> bool:
        try:
            quote_id = str(quote["quote_id"])
            resource = str(quote["resource"])
            price_atomic = parse_atomic_usdc(quote["price_atomic"])
            price_version = int(quote["price_version"])
            payee = str(quote["payee"])
            expires_at = int(quote["expires_at"])
            provided_sig = str(quote["signature"])
        except (KeyError, TypeError, ValueError):
            return False
        expected = sign_quote_fields(
            quote_secret=self._quote_secret,
            quote_id=quote_id,
            resource=resource,
            price_atomic=price_atomic,
            price_version=price_version,
            payee=payee,
            expires_at=expires_at,
        )
        return hmac.compare_digest(expected, provided_sig)

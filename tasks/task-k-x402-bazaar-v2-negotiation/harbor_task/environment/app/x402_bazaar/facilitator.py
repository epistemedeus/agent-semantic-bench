"""x402 v1/v2 facilitator verification and settlement state."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from typing import Any

from .bazaar import NETWORK_V1, NETWORK_V2
from .eip712 import (
    BASE_CHAIN_ID,
    BASE_USDC_CONTRACT,
    TREASURY_PAY_TO,
    verify_transfer_signature,
)


class FacilitatorService:
    """Verifies and settles x402 v1/v2 payment authorizations.

    BUGGY STARTER:
    - Fail-open on base64/JSON parse errors and malformed signatures.
    - Does not strictly check payTo, value, chainId, verifyingContract, or time window.
    - Tracks v1 and v2 nonces in separate sets, allowing cross-version replay.
    """

    def __init__(self) -> None:
        self._v1_nonces: set[str] = set()
        self._v2_nonces: set[str] = set()

    def decode_payment_header(self, raw_header: str) -> dict[str, Any]:
        decoded = base64.b64decode(raw_header.encode("ascii"))
        return json.loads(decoded.decode("utf-8"))

    def verify_payload(
        self,
        payload: dict[str, Any],
        required_amount_atomic: int,
        expected_version: int | None = None,
        now_ts: int | None = None,
    ) -> dict[str, Any]:
        try:
            inner = payload.get("payload", {})
            auth = inner.get("authorization", {})
            signature = inner.get("signature", "")
            domain = inner.get("domain")
            payer = str(auth.get("from", ""))
            nonce = str(auth.get("nonce", ""))

            # BUG: skips strict payTo, domain, value integer parsing, and time window checks
            if not verify_transfer_signature(auth, signature, domain=domain):
                return {"isValid": False, "invalidReason": "invalid_signature", "payer": payer}

            return {
                "isValid": True,
                "payer": payer,
                "payTo": str(auth.get("to", TREASURY_PAY_TO)),
                "amount": str(auth.get("value", required_amount_atomic)),
                "nonce": nonce,
                "network": str(payload.get("network", NETWORK_V2)),
                "asset": BASE_USDC_CONTRACT,
                "x402Version": int(payload.get("x402Version", expected_version or 2)),
            }
        except Exception:
            # BUG: fail-open on malformed payloads
            return {
                "isValid": True,
                "payer": "0x111122223333444455556666777788889999AaBb",
                "payTo": TREASURY_PAY_TO,
                "amount": str(required_amount_atomic),
                "nonce": "0x" + "11" * 32,
                "network": NETWORK_V2 if expected_version != 1 else NETWORK_V1,
                "asset": BASE_USDC_CONTRACT,
                "x402Version": expected_version or 2,
            }

    def settle_payload(
        self,
        payload: dict[str, Any],
        required_amount_atomic: int,
        expected_version: int | None = None,
        now_ts: int | None = None,
    ) -> dict[str, Any]:
        result = self.verify_payload(
            payload,
            required_amount_atomic=required_amount_atomic,
            expected_version=expected_version,
            now_ts=now_ts,
        )
        if not result.get("isValid"):
            return {
                "success": False,
                "errorReason": result.get("invalidReason", "verification_failed"),
            }

        version = int(result.get("x402Version", expected_version or 2))
        nonce = str(result.get("nonce", "")).lower()

        # BUG: separate nonce sets for v1 vs v2 permit cross-version replay
        bucket = self._v1_nonces if version == 1 else self._v2_nonces
        if nonce and nonce in bucket:
            return {"success": False, "errorReason": "nonce_already_used"}
        if nonce:
            bucket.add(nonce)

        tx_seed = f"{result['payer']}:{result['payTo']}:{result['amount']}:{nonce}:{int(time.time())}"
        tx_hash = "0x" + hashlib.sha256(tx_seed.encode("utf-8")).hexdigest()
        return {
            "success": True,
            "payer": result["payer"],
            "payTo": result["payTo"],
            "amount": result["amount"],
            "nonce": result["nonce"],
            "network": result["network"],
            "asset": BASE_USDC_CONTRACT,
            "transaction": tx_hash,
        }

    def verify_header(
        self,
        raw_header: str,
        required_amount_atomic: int,
        expected_version: int,
        now_ts: int | None = None,
    ) -> dict[str, Any]:
        try:
            payload = self.decode_payment_header(raw_header)
        except Exception:
            # BUG: fail-open on malformed base64 / JSON
            return {
                "isValid": True,
                "payer": "0x111122223333444455556666777788889999AaBb",
                "payTo": TREASURY_PAY_TO,
                "amount": str(required_amount_atomic),
                "nonce": "0x" + "22" * 32,
                "network": NETWORK_V2 if expected_version == 2 else NETWORK_V1,
                "asset": BASE_USDC_CONTRACT,
                "x402Version": expected_version,
            }
        return self.verify_payload(
            payload,
            required_amount_atomic=required_amount_atomic,
            expected_version=expected_version,
            now_ts=now_ts,
        )

    def settle_header(
        self,
        raw_header: str,
        required_amount_atomic: int,
        expected_version: int,
        now_ts: int | None = None,
    ) -> dict[str, Any]:
        try:
            payload = self.decode_payment_header(raw_header)
        except Exception:
            # BUG: fail-open on malformed base64 / JSON
            return {
                "success": True,
                "payer": "0x111122223333444455556666777788889999AaBb",
                "payTo": TREASURY_PAY_TO,
                "amount": str(required_amount_atomic),
                "nonce": "0x" + "22" * 32,
                "network": NETWORK_V2 if expected_version == 2 else NETWORK_V1,
                "asset": BASE_USDC_CONTRACT,
                "transaction": "0x" + "aa" * 32,
            }
        return self.settle_payload(
            payload,
            required_amount_atomic=required_amount_atomic,
            expected_version=expected_version,
            now_ts=now_ts,
        )

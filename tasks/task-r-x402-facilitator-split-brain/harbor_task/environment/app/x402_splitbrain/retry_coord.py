"""Retry coordinator connecting gateway, nonces, facilitator, and ledger."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any

from .assets import AssetSpec
from .facilitator import AsyncFacilitator, FacilitatorRejectedError, FacilitatorTimeoutError
from .ledger import LedgerStore
from .nonces import NonceStore


@dataclass(frozen=True)
class CoordinationResult:
    status_code: int
    body: dict[str, Any]
    headers: dict[str, str]
    replayed: bool = False


class RetryCoordinator:
    """Starter defect: in-memory cache checked before await; no single-flight;
    optimistically returns 200 on ambiguous timeout; no fingerprint conflict check.
    """

    def __init__(
        self,
        *,
        facilitator: AsyncFacilitator,
        ledger: LedgerStore,
        nonces: NonceStore,
    ) -> None:
        self._facilitator = facilitator
        self._ledger = ledger
        self._nonces = nonces
        self._completed_cache: dict[str, CoordinationResult] = {}

    async def execute_payment(
        self,
        *,
        idempotency_key: str,
        request_fingerprint: str,
        asset: AssetSpec,
        payer: str,
        pay_to: str,
        amount_atomic: int,
        nonce: str,
        resource_path: str,
        response_payload_builder: Any,
        delay_ms: int = 0,
        sim_mode: str = "normal",
    ) -> CoordinationResult:
        # Starter defect: race window before await + ignores request_fingerprint!
        cached = self._completed_cache.get(idempotency_key)
        if cached is not None:
            return cached

        self._nonces.reserve_nonce(asset.canonical_chain, payer, nonce, idempotency_key)

        try:
            outcome = await self._facilitator.settle(
                idempotency_key=idempotency_key,
                chain=asset.canonical_chain,
                payer=payer,
                pay_to=pay_to,
                amount_atomic=amount_atomic,
                nonce=nonce,
                delay_ms=delay_ms,
                sim_mode=sim_mode,
            )
            tx_hash = outcome.tx_hash
        except FacilitatorTimeoutError as exc:
            # Starter defect: optimistically treats ambiguous timeout as settled 200 OK!
            tx_hash = f"optimistic_{exc.tx_ref}"
        except FacilitatorRejectedError as exc:
            self._nonces.release_nonce(asset.canonical_chain, payer, nonce)
            return CoordinationResult(
                status_code=402,
                body={"error": exc.code, "message": exc.message},
                headers={"Content-Type": "application/json"},
            )

        self._ledger.credit(
            idempotency_key=idempotency_key,
            rail_key=asset.rail_key,
            amount_atomic=amount_atomic,
            decimals=asset.decimals,
            tx_hash=tx_hash,
        )
        self._nonces.mark_settled(asset.canonical_chain, payer, nonce)

        receipt = {
            "success": True,
            "transaction": tx_hash,
            "network": asset.canonical_chain,
            "asset": asset.contract,
            "payer": payer,
            "payTo": pay_to,
            "amount": str(amount_atomic),
            "idempotencyKey": idempotency_key,
        }
        receipt_b64 = base64.b64encode(
            json.dumps(receipt, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).decode("ascii")

        body = response_payload_builder(tx_hash, receipt)
        result = CoordinationResult(
            status_code=200,
            body=body,
            headers={
                "Content-Type": "application/json",
                "PAYMENT-RESPONSE": receipt_b64,
            },
        )
        self._completed_cache[idempotency_key] = result
        return result

    async def reconcile_pending(self) -> dict[str, Any]:
        # Starter defect: no-op reconciliation.
        return {
            "reconciled_settled": 0,
            "reconciled_failed": 0,
            "still_pending": 0,
        }

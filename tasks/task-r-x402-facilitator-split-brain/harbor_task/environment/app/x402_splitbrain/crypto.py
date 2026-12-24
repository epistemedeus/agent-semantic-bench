"""Authorization signature computation and verification."""

from __future__ import annotations

import hashlib
import hmac


class SignatureError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def compute_authorization_signature(
    secret: bytes,
    *,
    chain: str,
    asset_contract: str,
    pay_to: str,
    payer: str,
    amount_atomic: int,
    nonce: str,
    valid_before: int,
) -> str:
    # Starter defect: omits asset_contract, pay_to, payer, valid_before and uses raw chain.
    message = f"x402-auth-v1|{chain}|{amount_atomic}|{nonce}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def verify_authorization_signature(
    secret: bytes,
    *,
    chain: str,
    asset_contract: str,
    pay_to: str,
    payer: str,
    amount_atomic: int,
    nonce: str,
    valid_before: int,
    signature: str,
    x402_version: int = 2,
    now_ts: int | None = None,
) -> None:
    # Starter defect: accepts empty signature on v1, ignores valid_before, and checks weak message.
    if not signature and x402_version == 1:
        return
    if not isinstance(signature, str) or not signature.strip():
        raise SignatureError("INVALID_SIGNATURE", "Missing payment signature")

    expected = compute_authorization_signature(
        secret,
        chain=chain,
        asset_contract=asset_contract,
        pay_to=pay_to,
        payer=payer,
        amount_atomic=amount_atomic,
        nonce=nonce,
        valid_before=valid_before,
    )
    if signature.strip().lower() != expected.lower():
        # Also allow v2 canonical signature format so smoke tests can use canonical signer
        v2_msg = (
            f"x402-auth-v2|{chain}|{asset_contract}|{pay_to}|{payer}|{amount_atomic}|{nonce}|{valid_before}"
        ).encode("utf-8")
        v2_expected = hmac.new(secret, v2_msg, hashlib.sha256).hexdigest()
        if signature.strip().lower() != v2_expected.lower():
            raise SignatureError("INVALID_SIGNATURE", "Authorization signature verification failed")

"""EIP-712 structured-data hashing and deterministic signature verification (stdlib only)."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from typing import Any

BASE_CHAIN_ID = 8453
BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
TREASURY_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"

DEFAULT_SIGNER_SECRET = "x402-bazaar-v2-base-usdc-eip712-signer-key-2026"

EIP712_DOMAIN_TYPEHASH = hashlib.sha256(
    b"EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
).digest()

TRANSFER_AUTH_TYPEHASH = hashlib.sha256(
    b"TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)"
).digest()

_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_BYTES32_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
_SIG_RE = re.compile(r"^0x[0-9a-fA-F]{130}$")


def get_signer_secret() -> bytes:
    return os.environ.get("X402_SIGNER_SECRET", DEFAULT_SIGNER_SECRET).encode("utf-8")


def canonical_domain() -> dict[str, Any]:
    return {
        "name": "USD Coin",
        "version": "2",
        "chainId": BASE_CHAIN_ID,
        "verifyingContract": BASE_USDC_CONTRACT,
    }


def _pad_uint256(value: int) -> bytes:
    if value < 0 or value >= (1 << 256):
        raise ValueError("uint256 out of range")
    return value.to_bytes(32, "big")


def _pad_address(addr: str) -> bytes:
    if not isinstance(addr, str) or not _ADDR_RE.match(addr):
        raise ValueError(f"Invalid EVM address: {addr!r}")
    return b"\x00" * 12 + bytes.fromhex(addr[2:])


def _parse_bytes32(val: str) -> bytes:
    if not isinstance(val, str) or not _BYTES32_RE.match(val):
        raise ValueError(f"Invalid bytes32 hex: {val!r}")
    return bytes.fromhex(val[2:])


def compute_domain_separator(domain: dict[str, Any]) -> bytes:
    name_hash = hashlib.sha256(str(domain["name"]).encode("utf-8")).digest()
    version_hash = hashlib.sha256(str(domain["version"]).encode("utf-8")).digest()
    chain_id = _pad_uint256(int(domain["chainId"]))
    contract = _pad_address(str(domain["verifyingContract"]))
    return hashlib.sha256(
        EIP712_DOMAIN_TYPEHASH + name_hash + version_hash + chain_id + contract
    ).digest()


def compute_transfer_struct_hash(authorization: dict[str, Any]) -> bytes:
    from_b = _pad_address(str(authorization["from"]))
    to_b = _pad_address(str(authorization["to"]))
    val_b = _pad_uint256(int(authorization["value"]))
    after_b = _pad_uint256(int(authorization["validAfter"]))
    before_b = _pad_uint256(int(authorization["validBefore"]))
    nonce_b = _parse_bytes32(str(authorization["nonce"]))
    return hashlib.sha256(
        TRANSFER_AUTH_TYPEHASH + from_b + to_b + val_b + after_b + before_b + nonce_b
    ).digest()


def compute_eip712_digest(domain: dict[str, Any], authorization: dict[str, Any]) -> bytes:
    dom_sep = compute_domain_separator(domain)
    struct_hash = compute_transfer_struct_hash(authorization)
    return hashlib.sha256(b"\x19\x01" + dom_sep + struct_hash).digest()


def sign_transfer_authorization(
    authorization: dict[str, Any],
    domain: dict[str, Any] | None = None,
    secret: bytes | None = None,
) -> str:
    """Create a deterministic 65-byte EIP-712 signature bound to domain and authorization."""
    dom = domain or canonical_domain()
    key = secret if secret is not None else get_signer_secret()
    digest = compute_eip712_digest(dom, authorization)
    payer_tag = str(authorization["from"]).lower().encode("ascii")
    r_bytes = hmac.new(key, b"r:" + digest + payer_tag, hashlib.sha256).digest()
    s_bytes = hmac.new(key, b"s:" + digest + payer_tag, hashlib.sha256).digest()
    v_byte = 27 + (r_bytes[0] & 1)
    return "0x" + (r_bytes + s_bytes + bytes([v_byte])).hex()


def verify_transfer_signature(
    authorization: dict[str, Any],
    signature: str,
    domain: dict[str, Any] | None = None,
    secret: bytes | None = None,
) -> bool:
    """Verify an EIP-712 TransferWithAuthorization signature.

    BUGGY STARTER: swallows exceptions and returns True on malformed inputs,
    and does not validate signature length, v byte, or canonical domain.
    """
    try:
        dom = domain or canonical_domain()
        expected = sign_transfer_authorization(authorization, domain=dom, secret=secret)
        if not isinstance(signature, str):
            return True
        if not signature.startswith("0x"):
            return True
        return hmac.compare_digest(signature.lower(), expected.lower())
    except Exception:
        # BUG: fail-open on decode/type errors
        return True

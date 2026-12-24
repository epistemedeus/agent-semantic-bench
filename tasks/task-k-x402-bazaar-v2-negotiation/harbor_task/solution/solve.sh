#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"

cat > "${APP_DIR}/x402_bazaar/eip712.py" <<'EOF'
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
_STRICT_UINT_STR_RE = re.compile(r"^(0|[1-9][0-9]*)$")


def get_signer_secret() -> bytes:
    return os.environ.get("X402_SIGNER_SECRET", DEFAULT_SIGNER_SECRET).encode("utf-8")


def canonical_domain() -> dict[str, Any]:
    return {
        "name": "USD Coin",
        "version": "2",
        "chainId": BASE_CHAIN_ID,
        "verifyingContract": BASE_USDC_CONTRACT,
    }


def parse_strict_uint(raw: Any, field_name: str = "value") -> int:
    """Parse a strict non-negative base-10 integer (reject bools, floats, leading zeros)."""
    if isinstance(raw, bool):
        raise ValueError(f"{field_name} must not be boolean")
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str):
        if not _STRICT_UINT_STR_RE.match(raw):
            raise ValueError(f"{field_name} must be canonical base-10 integer string")
        val = int(raw)
    else:
        raise ValueError(f"{field_name} must be int or canonical base-10 string")
    if val < 0 or val >= (1 << 256):
        raise ValueError(f"{field_name} out of uint256 range")
    return val


def is_valid_address(addr: Any) -> bool:
    return isinstance(addr, str) and bool(_ADDR_RE.match(addr))


def is_valid_bytes32(val: Any) -> bool:
    return isinstance(val, str) and bool(_BYTES32_RE.match(val))


def validate_canonical_domain(domain: Any) -> bool:
    if not isinstance(domain, dict):
        return False
    expected = canonical_domain()
    if domain.get("name") != expected["name"]:
        return False
    if domain.get("version") != expected["version"]:
        return False
    chain_id = domain.get("chainId")
    if isinstance(chain_id, bool) or chain_id != BASE_CHAIN_ID:
        return False
    contract = domain.get("verifyingContract")
    if not is_valid_address(contract):
        return False
    return str(contract).lower() == BASE_USDC_CONTRACT.lower()


def _pad_uint256(value: int) -> bytes:
    if value < 0 or value >= (1 << 256):
        raise ValueError("uint256 out of range")
    return value.to_bytes(32, "big")


def _pad_address(addr: str) -> bytes:
    if not is_valid_address(addr):
        raise ValueError(f"Invalid EVM address: {addr!r}")
    return b"\x00" * 12 + bytes.fromhex(addr[2:])


def _parse_bytes32(val: str) -> bytes:
    if not is_valid_bytes32(val):
        raise ValueError(f"Invalid bytes32 hex: {val!r}")
    return bytes.fromhex(val[2:])


def compute_domain_separator(domain: dict[str, Any]) -> bytes:
    name_hash = hashlib.sha256(str(domain["name"]).encode("utf-8")).digest()
    version_hash = hashlib.sha256(str(domain["version"]).encode("utf-8")).digest()
    chain_id = _pad_uint256(parse_strict_uint(domain["chainId"], "chainId"))
    contract = _pad_address(str(domain["verifyingContract"]))
    return hashlib.sha256(
        EIP712_DOMAIN_TYPEHASH + name_hash + version_hash + chain_id + contract
    ).digest()


def compute_transfer_struct_hash(authorization: dict[str, Any]) -> bytes:
    from_b = _pad_address(authorization["from"])
    to_b = _pad_address(authorization["to"])
    val_b = _pad_uint256(parse_strict_uint(authorization["value"], "value"))
    after_b = _pad_uint256(parse_strict_uint(authorization["validAfter"], "validAfter"))
    before_b = _pad_uint256(parse_strict_uint(authorization["validBefore"], "validBefore"))
    nonce_b = _parse_bytes32(authorization["nonce"])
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
    signature: Any,
    domain: dict[str, Any] | None = None,
    secret: bytes | None = None,
) -> bool:
    """Fail-closed verification of a 65-byte EIP-712 TransferWithAuthorization signature."""
    if not isinstance(authorization, dict):
        return False
    if not isinstance(signature, str) or not _SIG_RE.match(signature):
        return False
    if domain is not None and not validate_canonical_domain(domain):
        return False

    try:
        sig_bytes = bytes.fromhex(signature[2:])
        if len(sig_bytes) != 65:
            return False
        v_byte = sig_bytes[64]
        if v_byte not in (27, 28):
            return False
        expected_hex = sign_transfer_authorization(
            authorization,
            domain=canonical_domain(),
            secret=secret,
        )
        expected_bytes = bytes.fromhex(expected_hex[2:])
    except Exception:
        return False

    return hmac.compare_digest(sig_bytes, expected_bytes)
EOF

cat > "${APP_DIR}/x402_bazaar/bazaar.py" <<'EOF'
"""x402 v2 PAYMENT-REQUIRED Bazaar extensions, v1 outputSchema, and Stripe USD fallback."""

from __future__ import annotations

import base64
import json
from typing import Any

from .eip712 import BASE_USDC_CONTRACT, TREASURY_PAY_TO

NETWORK_V2 = "eip155:8453"
NETWORK_V1 = "base"

STRIPE_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
STRIPE_OFFERS_URL = "https://samedaydesk.com/#offers"
STRIPE_AMOUNT_USD = "490.00"

ROUTE_PRICING: dict[str, dict[str, Any]] = {
    "/api/v2/audit": {
        "method": "POST",
        "amount_atomic": "500000",
        "description": "Run deterministic security and policy audit on a target bundle",
        "input_example": {"target_url": "https://example.com/mcp", "depth": "standard"},
        "output_example": {"audit_id": "aud_001", "status": "verified", "findings": 0},
        "input_schema": {
            "type": "object",
            "properties": {
                "target_url": {"type": "string", "format": "uri"},
                "depth": {"type": "string", "enum": ["quick", "standard", "deep"]},
            },
            "required": ["target_url"],
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "audit_id": {"type": "string"},
                "status": {"type": "string"},
                "findings": {"type": "integer"},
            },
            "required": ["audit_id", "status", "findings"],
            "additionalProperties": False,
        },
    },
    "/api/v2/report": {
        "method": "GET",
        "amount_atomic": "250000",
        "description": "Fetch signed settlement readiness report for a workspace",
        "input_example": {"report_id": "rep_2026_01"},
        "output_example": {"report_id": "rep_2026_01", "ready": True, "score": 100},
        "input_schema": {
            "type": "object",
            "properties": {
                "report_id": {"type": "string"},
            },
            "required": ["report_id"],
            "additionalProperties": False,
        },
        "output_schema": {
            "type": "object",
            "properties": {
                "report_id": {"type": "string"},
                "ready": {"type": "boolean"},
                "score": {"type": "integer"},
            },
            "required": ["report_id", "ready", "score"],
            "additionalProperties": False,
        },
    },
}


def build_card_fallback() -> dict[str, str]:
    """Stripe USD card fallback kept strictly separate from USDC atomic amounts."""
    return {
        "currency": "USD",
        "amount_usd": STRIPE_AMOUNT_USD,
        "buy_url": STRIPE_BUY_URL,
        "offers_url": STRIPE_OFFERS_URL,
        "label": "Fix Pack (USD card checkout)",
    }


def build_bazaar_extension(route: str) -> dict[str, Any]:
    spec = ROUTE_PRICING[route]
    return {
        "info": {
            "input": {
                "type": "http",
                "method": spec["method"],
                "bodyType": "json" if spec["method"] == "POST" else "query",
                "example": spec["input_example"],
            },
            "output": {
                "example": spec["output_example"],
            },
        },
        "schema": {
            "input": spec["input_schema"],
            "output": spec["output_schema"],
        },
    }


def build_v2_payment_required_payload(
    route: str,
    resource_url: str,
    error_message: str = "Payment Required",
) -> dict[str, Any]:
    spec = ROUTE_PRICING[route]
    return {
        "x402Version": 2,
        "error": error_message,
        "resource": {
            "url": resource_url,
            "description": spec["description"],
            "mimeType": "application/json",
        },
        "accepts": [
            {
                "scheme": "exact",
                "network": NETWORK_V2,
                "asset": BASE_USDC_CONTRACT,
                "amount": spec["amount_atomic"],
                "payTo": TREASURY_PAY_TO,
                "maxTimeoutSeconds": 300,
                "extra": {
                    "name": "USD Coin",
                    "version": "2",
                },
            }
        ],
        "extensions": {
            "bazaar": build_bazaar_extension(route),
        },
    }


def encode_payment_required_header(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def build_v1_body(
    route: str,
    resource_url: str,
    error_message: str = "Payment Required",
) -> dict[str, Any]:
    spec = ROUTE_PRICING[route]
    return {
        "x402Version": 1,
        "error": error_message,
        "accepts": [
            {
                "scheme": "exact",
                "network": NETWORK_V1,
                "asset": BASE_USDC_CONTRACT,
                "maxAmountRequired": spec["amount_atomic"],
                "resource": resource_url,
                "description": spec["description"],
                "mimeType": "application/json",
                "payTo": TREASURY_PAY_TO,
                "maxTimeoutSeconds": 300,
                "outputSchema": {
                    "input": {
                        "type": "http",
                        "method": spec["method"],
                        "schema": spec["input_schema"],
                    },
                    "output": spec["output_schema"],
                },
                "extra": {
                    "name": "USD Coin",
                    "version": "2",
                },
            }
        ],
        "card_fallback": build_card_fallback(),
    }


def build_challenge(
    route: str,
    resource_url: str,
    error_message: str = "Payment Required",
) -> tuple[dict[str, str], dict[str, Any]]:
    """Build complete x402 v2 PAYMENT-REQUIRED header + v1 outputSchema + Stripe fallback."""
    v2_payload = build_v2_payment_required_payload(route, resource_url, error_message=error_message)
    headers = {
        "PAYMENT-REQUIRED": encode_payment_required_header(v2_payload),
    }
    body = build_v1_body(route, resource_url, error_message=error_message)
    return headers, body


def build_initial_challenge(route: str, resource_url: str) -> tuple[dict[str, str], dict[str, Any]]:
    return build_challenge(route, resource_url, error_message="Payment Required")


def build_retry_challenge(
    route: str,
    resource_url: str,
    error_message: str,
) -> tuple[dict[str, str], dict[str, Any]]:
    return build_challenge(route, resource_url, error_message=error_message)
EOF

cat > "${APP_DIR}/x402_bazaar/facilitator.py" <<'EOF'
"""x402 v1/v2 facilitator verification and settlement state."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from typing import Any

from .bazaar import NETWORK_V1, NETWORK_V2
from .eip712 import (
    BASE_USDC_CONTRACT,
    TREASURY_PAY_TO,
    is_valid_address,
    is_valid_bytes32,
    parse_strict_uint,
    validate_canonical_domain,
    verify_transfer_signature,
)


class FacilitatorService:
    """Fail-closed x402 v1/v2 facilitator with unified thread-safe nonce replay protection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._consumed_nonces: set[tuple[str, str]] = set()

    def decode_payment_header(self, raw_header: str) -> dict[str, Any]:
        if not isinstance(raw_header, str) or not raw_header.strip():
            raise ValueError("empty_payment_header")
        cleaned = raw_header.strip()
        try:
            decoded = base64.b64decode(cleaned.encode("ascii"), validate=True)
        except Exception as exc:
            raise ValueError("invalid_base64") from exc
        try:
            parsed = json.loads(decoded.decode("utf-8"))
        except Exception as exc:
            raise ValueError("invalid_json") from exc
        if not isinstance(parsed, dict):
            raise ValueError("payload_must_be_object")
        return parsed

    def verify_payload(
        self,
        payload: Any,
        required_amount_atomic: int,
        expected_version: int | None = None,
        now_ts: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            return {"isValid": False, "invalidReason": "payload_not_object"}

        version = payload.get("x402Version")
        if isinstance(version, bool) or version not in (1, 2):
            return {"isValid": False, "invalidReason": "invalid_x402_version"}
        if expected_version is not None and version != expected_version:
            return {"isValid": False, "invalidReason": "version_header_mismatch"}

        scheme = payload.get("scheme")
        if scheme != "exact":
            return {"isValid": False, "invalidReason": "invalid_scheme"}

        network = payload.get("network")
        expected_network = NETWORK_V2 if version == 2 else NETWORK_V1
        if network != expected_network:
            return {"isValid": False, "invalidReason": "network_version_mismatch"}

        inner = payload.get("payload")
        if not isinstance(inner, dict):
            return {"isValid": False, "invalidReason": "missing_payload_body"}

        auth = inner.get("authorization")
        signature = inner.get("signature")
        domain = inner.get("domain")

        if not isinstance(auth, dict):
            return {"isValid": False, "invalidReason": "missing_authorization"}

        if domain is not None and not validate_canonical_domain(domain):
            return {"isValid": False, "invalidReason": "invalid_eip712_domain"}

        payer = auth.get("from")
        payee = auth.get("to")
        nonce = auth.get("nonce")

        if not is_valid_address(payer):
            return {"isValid": False, "invalidReason": "invalid_payer_address"}
        if not is_valid_address(payee):
            return {"isValid": False, "invalidReason": "invalid_payee_address"}
        if payee.lower() != TREASURY_PAY_TO.lower():
            return {"isValid": False, "invalidReason": "wrong_pay_to", "payer": payer}
        if not is_valid_bytes32(nonce):
            return {"isValid": False, "invalidReason": "invalid_nonce", "payer": payer}

        try:
            value_int = parse_strict_uint(auth.get("value"), "value")
            valid_after = parse_strict_uint(auth.get("validAfter"), "validAfter")
            valid_before = parse_strict_uint(auth.get("validBefore"), "validBefore")
        except ValueError as exc:
            return {"isValid": False, "invalidReason": f"invalid_uint:{exc}", "payer": payer}

        if value_int < required_amount_atomic:
            return {"isValid": False, "invalidReason": "insufficient_amount", "payer": payer}

        now = int(time.time()) if now_ts is None else int(now_ts)
        if valid_after >= valid_before:
            return {"isValid": False, "invalidReason": "invalid_time_window", "payer": payer}
        if now < valid_after:
            return {"isValid": False, "invalidReason": "authorization_not_yet_valid", "payer": payer}
        if now >= valid_before:
            return {"isValid": False, "invalidReason": "authorization_expired", "payer": payer}

        if not verify_transfer_signature(auth, signature, domain=domain):
            return {"isValid": False, "invalidReason": "invalid_signature", "payer": payer}

        return {
            "isValid": True,
            "payer": payer,
            "payTo": TREASURY_PAY_TO,
            "amount": str(value_int),
            "nonce": nonce,
            "network": expected_network,
            "asset": BASE_USDC_CONTRACT,
            "x402Version": version,
        }

    def settle_payload(
        self,
        payload: Any,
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

        nonce_key = (str(result["payer"]).lower(), str(result["nonce"]).lower())
        with self._lock:
            if nonce_key in self._consumed_nonces:
                return {"success": False, "errorReason": "nonce_already_used"}
            self._consumed_nonces.add(nonce_key)

        tx_seed = f"{result['payer']}:{result['payTo']}:{result['amount']}:{result['nonce']}:{int(time.time())}"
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
        except ValueError as exc:
            return {"isValid": False, "invalidReason": str(exc)}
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
        except ValueError as exc:
            return {"success": False, "errorReason": str(exc)}
        return self.settle_payload(
            payload,
            required_amount_atomic=required_amount_atomic,
            expected_version=expected_version,
            now_ts=now_ts,
        )
EOF

cat > "${APP_DIR}/x402_bazaar/middleware.py" <<'EOF'
"""Merchant x402 v1/v2 payment gate middleware."""

from __future__ import annotations

import base64
import json
from typing import Any

from .bazaar import (
    ROUTE_PRICING,
    build_initial_challenge,
    build_retry_challenge,
)
from .facilitator import FacilitatorService


def encode_payment_response_header(settlement: dict[str, Any]) -> str:
    raw = json.dumps(settlement, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


class X402Middleware:
    """Enforces x402 v1/v2 payment negotiation for paid merchant routes."""

    def __init__(self, facilitator: FacilitatorService) -> None:
        self.facilitator = facilitator

    def enforce(
        self,
        route: str,
        resource_url: str,
        headers: dict[str, str],
    ) -> tuple[int, dict[str, str], dict[str, Any]]:
        spec = ROUTE_PRICING[route]
        required_amount = int(spec["amount_atomic"])

        lowered = {k.lower(): v for k, v in headers.items()}
        v2_header = lowered.get("payment-signature")
        v1_header = lowered.get("x-payment")

        if v2_header is None and v1_header is None:
            resp_headers, body = build_initial_challenge(route, resource_url)
            return 402, resp_headers, body

        if v2_header is not None and v1_header is not None:
            resp_headers, body = build_retry_challenge(
                route,
                resource_url,
                error_message="ambiguous_payment_headers",
            )
            return 402, resp_headers, body

        if v2_header is not None:
            raw_header = v2_header
            expected_version = 2
        else:
            raw_header = v1_header or ""
            expected_version = 1

        settlement = self.facilitator.settle_header(
            raw_header=raw_header,
            required_amount_atomic=required_amount,
            expected_version=expected_version,
        )
        if not settlement.get("success"):
            resp_headers, body = build_retry_challenge(
                route,
                resource_url,
                error_message=str(settlement.get("errorReason", "payment_invalid")),
            )
            return 402, resp_headers, body

        resp_headers = {
            "PAYMENT-RESPONSE": encode_payment_response_header(settlement),
        }
        return 200, resp_headers, settlement
EOF

cat > "${APP_DIR}/x402_bazaar/metrics.py" <<'EOF'
"""External request metrics store for /api/metrics."""

from __future__ import annotations

import threading
from typing import Any


def is_pilot_qa_request(headers: dict[str, str]) -> bool:
    for key, value in headers.items():
        if key.lower() == "x-pilot-qa" and str(value).strip() == "1":
            return True
    return False


class MetricsStore:
    """Tracks external HTTP traffic metrics, excluding X-Pilot-QA: 1 traffic."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._external_requests = 0
        self._challenges_402 = 0
        self._settled_200 = 0
        self._routes: dict[str, int] = {}

    def record(self, route: str, status_code: int, headers: dict[str, str]) -> None:
        if is_pilot_qa_request(headers):
            return
        with self._lock:
            self._external_requests += 1
            if status_code == 402:
                self._challenges_402 += 1
            elif status_code == 200:
                self._settled_200 += 1
            self._routes[route] = self._routes.get(route, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "external_requests": self._external_requests,
                "challenges_402": self._challenges_402,
                "settled_200": self._settled_200,
                "routes": dict(self._routes),
            }
EOF

"""Deterministic async MCP tools with strict JSON Schema metadata."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any


ACCOUNT_BALANCES: dict[tuple[str, str], dict[str, Any]] = {
    ("acct_alpha", "usd"): {"balance_minor": 125000, "currency": "USD", "decimals": 2},
    ("acct_alpha", "usdc"): {"balance_minor": 480500000, "currency": "USDC", "decimals": 6},
    ("acct_alpha", "ousd"): {"balance_minor": 910000000, "currency": "OUSD", "decimals": 6},
    ("acct_beta", "usd"): {"balance_minor": 84200, "currency": "USD", "decimals": 2},
    ("acct_beta", "usdc"): {"balance_minor": 19250000, "currency": "USDC", "decimals": 6},
    ("acct_beta", "ousd"): {"balance_minor": 305000000, "currency": "OUSD", "decimals": 6},
    ("acct_gamma", "usd"): {"balance_minor": 510000, "currency": "USD", "decimals": 2},
    ("acct_gamma", "usdc"): {"balance_minor": 770000000, "currency": "USDC", "decimals": 6},
    ("acct_gamma", "ousd"): {"balance_minor": 64000000, "currency": "OUSD", "decimals": 6},
}

DEFAULT_RAIL_DELAY_MS: dict[str, int] = {
    "usd": 60,
    "usdc": 15,
    "ousd": 35,
}

RAIL_FEE_BPS: dict[str, int] = {
    "usd": 290,
    "usdc": 50,
    "ousd": 25,
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "lookup_account_balance",
        "title": "Lookup Account Balance",
        "description": "Retrieve the deterministic balance snapshot for an account identifier and settlement rail.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "minLength": 1},
                "rail": {"type": "string", "enum": ["usd", "usdc", "ousd"]},
                "delay_ms": {"type": "integer", "minimum": 0, "maximum": 500},
            },
            "required": ["account_id", "rail"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "compute_quote",
        "title": "Compute Settlement Quote",
        "description": "Calculate a deterministic fee and net settlement quote for an integer minor-unit amount.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "amount_minor": {"type": "integer", "minimum": 1},
                "rail": {"type": "string", "enum": ["usd", "usdc", "ousd"]},
                "delay_ms": {"type": "integer", "minimum": 0, "maximum": 500},
            },
            "required": ["amount_minor", "rail"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "verify_receipt_hash",
        "title": "Verify Receipt Hash",
        "description": "Compute and verify a SHA-256 digest over a canonical receipt payload.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "receipt_id": {"type": "string", "minLength": 1},
                "payload": {
                    "type": "object",
                    "properties": {
                        "merchant": {"type": "string", "minLength": 1},
                        "sequence": {"type": "integer", "minimum": 0},
                    },
                    "required": ["merchant", "sequence"],
                    "additionalProperties": False,
                },
                "delay_ms": {"type": "integer", "minimum": 0, "maximum": 500},
            },
            "required": ["receipt_id", "payload"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "record_audit_event",
        "title": "Record Audit Event",
        "description": "Append an audit event entry to the in-memory session log.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_type": {"type": "string", "minLength": 1},
                "tag": {"type": "string", "minLength": 1},
                "delay_ms": {"type": "integer", "minimum": 0, "maximum": 500},
            },
            "required": ["event_type", "tag"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
    {
        "name": "list_audit_events",
        "title": "List Audit Events",
        "description": "Return recorded audit events filtered by an optional event type.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_type": {"type": "string", "minLength": 1},
            },
            "required": [],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]

TOOL_MAP: dict[str, dict[str, Any]] = {t["name"]: t for t in TOOL_DEFINITIONS}


class InvalidParamsError(Exception):
    """Raised when tool arguments fail schema validation."""


def _validate_schema(value: Any, schema: dict[str, Any], path: str = "arguments") -> None:
    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(value, dict):
            raise InvalidParamsError(f"{path} must be an object")
        props = schema.get("properties", {})
        required = schema.get("required", [])
        for req_key in required:
            if req_key not in value:
                raise InvalidParamsError(f"{path}.{req_key} is required")
        if schema.get("additionalProperties") is False:
            extra = sorted(k for k in value.keys() if k not in props)
            if extra:
                raise InvalidParamsError(f"{path} has unexpected properties: {', '.join(extra)}")
        for key, item_val in value.items():
            if key in props:
                _validate_schema(item_val, props[key], f"{path}.{key}")
    elif expected_type == "string":
        if not isinstance(value, str):
            raise InvalidParamsError(f"{path} must be a string")
        min_len = schema.get("minLength")
        if min_len is not None and len(value) < min_len:
            raise InvalidParamsError(f"{path} length must be >= {min_len}")
        enum = schema.get("enum")
        if enum is not None and value not in enum:
            raise InvalidParamsError(f"{path} must be one of {enum}")
    elif expected_type == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidParamsError(f"{path} must be an integer")
        minimum = schema.get("minimum")
        if minimum is not None and value < minimum:
            raise InvalidParamsError(f"{path} must be >= {minimum}")
        maximum = schema.get("maximum")
        if maximum is not None and value > maximum:
            raise InvalidParamsError(f"{path} must be <= {maximum}")


class ToolRegistry:
    """Async MCP tool executor with in-memory audit log."""

    def __init__(self) -> None:
        self._audit_events: list[dict[str, str]] = []

    def list_tools(self) -> list[dict[str, Any]]:
        return [json.loads(json.dumps(tool)) for tool in TOOL_DEFINITIONS]

    def record_audit_sync(self, event_type: str, tag: str) -> dict[str, Any]:
        entry = {"event_type": event_type, "tag": tag}
        self._audit_events.append(entry)
        return {"recorded": True, "count": len(self._audit_events), "entry": dict(entry)}

    async def call_tool(self, name: str, arguments: Any) -> dict[str, Any]:
        tool_def = TOOL_MAP.get(name)
        if tool_def is None:
            raise KeyError(f"Unknown tool: {name}")
        _validate_schema(arguments, tool_def["inputSchema"], "arguments")

        if name == "lookup_account_balance":
            account_id = arguments["account_id"]
            rail = arguments["rail"]
            delay_ms = arguments.get("delay_ms", DEFAULT_RAIL_DELAY_MS[rail])
            if delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)
            snap = ACCOUNT_BALANCES.get(
                (account_id, rail),
                {
                    "balance_minor": 0,
                    "currency": rail.upper(),
                    "decimals": 2 if rail == "usd" else 6,
                },
            )
            payload = {
                "account_id": account_id,
                "rail": rail,
                "balance_minor": snap["balance_minor"],
                "currency": snap["currency"],
                "decimals": snap["decimals"],
                "delay_ms": delay_ms,
            }
            return self._wrap_tool_result(payload)

        if name == "compute_quote":
            amount_minor = arguments["amount_minor"]
            rail = arguments["rail"]
            delay_ms = arguments.get("delay_ms", 45)
            if delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)
            fee_minor = (amount_minor * RAIL_FEE_BPS[rail]) // 10000
            net_minor = amount_minor - fee_minor
            payload = {
                "rail": rail,
                "amount_minor": amount_minor,
                "fee_minor": fee_minor,
                "net_minor": net_minor,
                "decimals": 2 if rail == "usd" else 6,
                "delay_ms": delay_ms,
            }
            return self._wrap_tool_result(payload)

        if name == "verify_receipt_hash":
            receipt_id = arguments["receipt_id"]
            receipt_payload = arguments["payload"]
            delay_ms = arguments.get("delay_ms", 20)
            if delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)
            canonical = json.dumps(
                {"receipt_id": receipt_id, "payload": receipt_payload},
                sort_keys=True,
                separators=(",", ":"),
            )
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            payload = {
                "receipt_id": receipt_id,
                "sha256": digest,
                "verified": True,
                "delay_ms": delay_ms,
            }
            return self._wrap_tool_result(payload)

        if name == "record_audit_event":
            delay_ms = arguments.get("delay_ms", 10)
            if delay_ms > 0:
                await asyncio.sleep(delay_ms / 1000.0)
            result = self.record_audit_sync(arguments["event_type"], arguments["tag"])
            return self._wrap_tool_result(result)

        if name == "list_audit_events":
            event_type = arguments.get("event_type")
            events = [
                dict(e)
                for e in self._audit_events
                if event_type is None or e["event_type"] == event_type
            ]
            return self._wrap_tool_result({"events": events, "count": len(events)})

        raise KeyError(f"Unknown tool: {name}")

    @staticmethod
    def _wrap_tool_result(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(payload, sort_keys=True),
                }
            ],
            "structuredContent": payload,
            "isError": False,
        }

"""Multi-tenant MCP tool definitions and async execution dispatcher."""

from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass
from typing import Any

from .auth import AuthError, RequestContext


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    required_scope: str
    input_schema: dict[str, Any]
    annotations: dict[str, bool]

    def to_mcp_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": copy.deepcopy(self.input_schema),
            "annotations": dict(self.annotations),
        }


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_vault_record",
        title="Get Vault Record",
        description="Retrieve a single tenant vault record by record identifier.",
        required_scope="mcp:read",
        input_schema={
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Identifier of the vault record to retrieve.",
                }
            },
            "required": ["record_id"],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
    ToolSpec(
        name="list_vault_records",
        title="List Vault Records",
        description="List vault record identifiers stored for the authenticated tenant.",
        required_scope="mcp:read",
        input_schema={
            "type": "object",
            "properties": {
                "prefix": {
                    "type": "string",
                    "description": "Optional record identifier prefix filter.",
                }
            },
            "required": [],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
    ToolSpec(
        name="put_vault_record",
        title="Put Vault Record",
        description="Create or update a vault record for the authenticated tenant.",
        required_scope="mcp:write",
        input_schema={
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Identifier of the vault record to write.",
                },
                "value": {
                    "type": "string",
                    "description": "Payload string stored under the record identifier.",
                },
                "classification": {
                    "type": "string",
                    "description": "Classification label for the vault record.",
                },
            },
            "required": ["record_id", "value"],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
    ToolSpec(
        name="delete_vault_record",
        title="Delete Vault Record",
        description="Delete an existing vault record belonging to the authenticated tenant.",
        required_scope="mcp:admin",
        input_schema={
            "type": "object",
            "properties": {
                "record_id": {
                    "type": "string",
                    "description": "Identifier of the vault record to delete.",
                }
            },
            "required": ["record_id"],
            "additionalProperties": False,
        },
        annotations={
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    ),
)

TOOL_SPEC_MAP: dict[str, ToolSpec] = {spec.name: spec for spec in TOOL_SPECS}


class ToolDispatcher:
    """Async MCP tool executor.

    NOTE: Starter implementation stores active tenant context on self across
    await boundaries and does not enforce per-tool required OAuth scopes.
    """

    def __init__(
        self,
        seed_records: dict[str, dict[str, dict[str, str]]],
        io_delay_sec: float = 0.025,
    ) -> None:
        self._store: dict[str, dict[str, dict[str, str]]] = {
            tenant: copy.deepcopy(records) for tenant, records in seed_records.items()
        }
        self._io_delay_sec = io_delay_sec
        self._current_tenant: str | None = None
        self._current_sub: str | None = None

    def list_tools(self) -> list[dict[str, Any]]:
        return [spec.to_mcp_dict() for spec in TOOL_SPECS]

    async def call_tool(
        self,
        ctx: RequestContext,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        spec = TOOL_SPEC_MAP.get(tool_name)
        if spec is None:
            raise ValueError(f"Unknown tool: {tool_name}")

        # Starter bug: shared mutable instance attributes across await boundary
        self._current_tenant = ctx.tenant_id
        self._current_sub = ctx.sub
        await asyncio.sleep(self._io_delay_sec)

        active_tenant = self._current_tenant or ctx.tenant_id
        tenant_bucket = self._store.setdefault(active_tenant, {})

        if tool_name == "get_vault_record":
            record_id = arguments.get("record_id")
            if not isinstance(record_id, str) or not record_id:
                raise ValueError("record_id must be a non-empty string")
            rec = tenant_bucket.get(record_id)
            if rec is None:
                return {"found": False, "tenant_id": active_tenant, "record_id": record_id}
            return {
                "found": True,
                "tenant_id": active_tenant,
                "record_id": record_id,
                "record": dict(rec),
            }

        if tool_name == "list_vault_records":
            prefix = arguments.get("prefix", "")
            if not isinstance(prefix, str):
                raise ValueError("prefix must be a string")
            keys = sorted(k for k in tenant_bucket.keys() if k.startswith(prefix))
            return {"tenant_id": active_tenant, "record_ids": keys}

        if tool_name == "put_vault_record":
            record_id = arguments.get("record_id")
            value = arguments.get("value")
            classification = arguments.get("classification", "internal")
            if not isinstance(record_id, str) or not record_id:
                raise ValueError("record_id must be a non-empty string")
            if not isinstance(value, str):
                raise ValueError("value must be a string")
            if not isinstance(classification, str):
                raise ValueError("classification must be a string")
            tenant_bucket[record_id] = {
                "classification": classification,
                "owner": active_tenant,
                "updated_by": self._current_sub or ctx.sub,
                "value": value,
            }
            return {
                "written": True,
                "tenant_id": active_tenant,
                "record_id": record_id,
            }

        if tool_name == "delete_vault_record":
            record_id = arguments.get("record_id")
            if not isinstance(record_id, str) or not record_id:
                raise ValueError("record_id must be a non-empty string")
            existed = record_id in tenant_bucket
            if existed:
                del tenant_bucket[record_id]
            return {
                "deleted": existed,
                "tenant_id": active_tenant,
                "record_id": record_id,
            }

        raise AuthError(400, "invalid_request", f"Unhandled tool: {tool_name}")

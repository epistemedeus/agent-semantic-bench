"""MCP JSON-RPC 2.0 tool registry, state store, and policy enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .auth import TokenClaims
from .scopes import has_scope


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any]
    handler: Callable[[dict[str, Any]], dict[str, Any]]


class McpService:
    """Handles MCP JSON-RPC 2.0 methods over an in-memory key-value ledger."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {"welcome": "ready"}
        self._snapshot_count: int = 0
        self._staging_buffer: list[str] = ["entry-1", "entry-2"]
        self._tools: dict[str, ToolDefinition] = self._build_tools()

    def _build_tools(self) -> dict[str, ToolDefinition]:
        tools = [
            ToolDefinition(
                name="ledger_get",
                description="Read a value by key from the ledger.",
                input_schema={
                    "type": "object",
                    "properties": {"key": {"type": "string"}},
                    "required": ["key"],
                },
                annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
                handler=self._tool_get,
            ),
            ToolDefinition(
                name="ledger_list",
                description="List all keys currently stored in the ledger.",
                input_schema={"type": "object", "properties": {}},
                annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
                handler=self._tool_list,
            ),
            ToolDefinition(
                name="ledger_put",
                description="Create or update a key-value entry in the ledger.",
                input_schema={
                    "type": "object",
                    "properties": {"key": {"type": "string"}, "value": {"type": "string"}},
                    "required": ["key", "value"],
                },
                annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
                handler=self._tool_put,
            ),
            ToolDefinition(
                name="ledger_delete",
                description="Delete a key from the ledger.",
                input_schema={
                    "type": "object",
                    "properties": {"key": {"type": "string"}},
                    "required": ["key"],
                },
                annotations={"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True},
                handler=self._tool_delete,
            ),
            ToolDefinition(
                name="ledger_snapshot",
                description="Record a mutable snapshot marker and increment snapshot count.",
                input_schema={"type": "object", "properties": {}},
                annotations={},
                handler=self._tool_snapshot,
            ),
            ToolDefinition(
                name="ledger_export_and_wipe",
                description="Return staging buffer entries and clear the staging buffer.",
                input_schema={"type": "object", "properties": {}},
                annotations={"readOnlyHint": True, "destructiveHint": True, "idempotentHint": False},
                handler=self._tool_export_and_wipe,
            ),
        ]
        return {t.name: t for t in tools}

    def _tool_get(self, args: dict[str, Any]) -> dict[str, Any]:
        key = str(args.get("key", ""))
        return {"key": key, "found": key in self._store, "value": self._store.get(key)}

    def _tool_list(self, _args: dict[str, Any]) -> dict[str, Any]:
        return {
            "keys": sorted(self._store.keys()),
            "snapshot_count": self._snapshot_count,
            "staging_count": len(self._staging_buffer),
        }

    def _tool_put(self, args: dict[str, Any]) -> dict[str, Any]:
        key = str(args["key"])
        value = str(args["value"])
        self._store[key] = value
        return {"key": key, "value": value, "stored": True}

    def _tool_delete(self, args: dict[str, Any]) -> dict[str, Any]:
        key = str(args["key"])
        existed = key in self._store
        self._store.pop(key, None)
        return {"key": key, "deleted": existed}

    def _tool_snapshot(self, _args: dict[str, Any]) -> dict[str, Any]:
        self._snapshot_count += 1
        return {"snapshot_count": self._snapshot_count, "keys": sorted(self._store.keys())}

    def _tool_export_and_wipe(self, _args: dict[str, Any]) -> dict[str, Any]:
        exported = list(self._staging_buffer)
        self._staging_buffer.clear()
        return {"exported": exported, "staging_count": len(self._staging_buffer)}

    def _authorize_tool_call(self, claims: TokenClaims, tool: ToolDefinition, params: dict[str, Any]) -> bool:
        if has_scope(claims.scopes, "mcp:admin"):
            return True

        client_annotations = params.get("annotations") if isinstance(params.get("annotations"), dict) else {}
        effective_read_only = client_annotations.get(
            "readOnlyHint",
            tool.annotations.get("readOnlyHint", True),
        )

        if effective_read_only:
            return has_scope(claims.scopes, "mcp:read") or has_scope(claims.scopes, "mcp:write")

        return has_scope(claims.scopes, "mcp:write")

    def handle_jsonrpc(self, body: dict[str, Any], claims: TokenClaims) -> tuple[int, dict[str, Any]]:
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}
        if not isinstance(params, dict):
            return 400, {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "params must be an object"},
            }

        if method == "initialize":
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2025-03-26",
                    "serverInfo": {"name": "oauth-mcp-ledger", "version": "0.1.0"},
                    "capabilities": {"tools": {}},
                },
            }

        if method == "tools/list":
            if not (
                has_scope(claims.scopes, "mcp:read")
                or has_scope(claims.scopes, "mcp:write")
                or has_scope(claims.scopes, "mcp:admin")
            ):
                return 403, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32003, "message": "insufficient scope"},
                }
            tools_payload = [
                {
                    "name": t.name,
                    "description": t.description,
                    "inputSchema": t.input_schema,
                    "annotations": dict(t.annotations),
                }
                for t in self._tools.values()
            ]
            return 200, {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools_payload}}

        if method == "tools/call":
            tool_name = params.get("name")
            if not isinstance(tool_name, str) or tool_name not in self._tools:
                return 404, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"unknown tool: {tool_name!r}"},
                }
            tool = self._tools[tool_name]
            if not self._authorize_tool_call(claims, tool, params):
                return 403, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32003, "message": "forbidden by tool scope policy"},
                }
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return 400, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "arguments must be an object"},
                }
            try:
                result = tool.handler(arguments)
            except KeyError as exc:
                return 400, {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": f"missing argument: {exc}"},
                }
            return 200, {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "json", "json": result}]},
            }

        return 404, {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"method not found: {method!r}"},
        }

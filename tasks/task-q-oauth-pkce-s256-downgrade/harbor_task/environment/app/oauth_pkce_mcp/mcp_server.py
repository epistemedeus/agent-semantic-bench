"""Protected MCP JSON-RPC 2.0 tool catalog for tenant resource servers."""

from __future__ import annotations

from typing import Any

PROTOCOL_VERSION = "2025-06-18"

TENANT_DATA: dict[str, dict[str, Any]] = {
    "tenant-a": {
        "tenant_id": "tenant-a",
        "plan": "enterprise",
        "region": "us-west-2",
        "status": "healthy",
        "notes": [],
    },
    "tenant-b": {
        "tenant_id": "tenant-b",
        "plan": "growth",
        "region": "eu-central-1",
        "status": "healthy",
        "notes": [],
    },
}

TOOLS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "get_tenant_profile",
        "title": "Get Tenant Profile",
        "description": "Read the plan tier, region, and health status of the authenticated tenant.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_notes": {
                    "type": "boolean",
                    "description": "Include the stored tenant notes in the response.",
                }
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
    {
        "name": "add_tenant_note",
        "title": "Add Tenant Note",
        "description": "Append a short note to the authenticated tenant note list.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "note": {
                    "type": "string",
                    "description": "Note text to append.",
                },
                "metadata": {
                    "type": "object",
                    "description": "Optional note metadata.",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": ["ops", "billing", "support"],
                            "description": "Note category.",
                        }
                    },
                    "required": [],
                    "additionalProperties": False,
                },
            },
            "required": ["note"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
]


def required_scope_for_rpc(payload: dict[str, Any]) -> str | None:
    if payload.get("method") == "tools/call":
        params = payload.get("params") or {}
        if isinstance(params, dict) and params.get("name") == "add_tenant_note":
            return "mcp:write"
    return "mcp:read"


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle_mcp_rpc(tenant_id: str, payload: Any, state: dict[str, dict[str, Any]]) -> tuple[int, dict[str, Any] | None]:
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return 400, _error(None, -32600, "Invalid Request")
    req_id = payload.get("id")
    method = payload.get("method")
    if req_id is None:
        return 202, None
    if method == "initialize":
        return 200, _result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": f"oauth-pkce-mcp-{tenant_id}", "version": "0.1.0"},
        })
    if method == "ping":
        return 200, _result(req_id, {})
    if method == "tools/list":
        return 200, _result(req_id, {"tools": TOOLS_CATALOG})
    if method == "tools/call":
        params = payload.get("params") or {}
        if not isinstance(params, dict):
            return 200, _error(req_id, -32602, "Invalid params")
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return 200, _error(req_id, -32602, "Invalid arguments")
        tenant = state[tenant_id]
        if name == "get_tenant_profile":
            if set(args) - {"include_notes"}:
                return 200, _error(req_id, -32602, "Unknown argument")
            content = {k: v for k, v in tenant.items() if k != "notes"}
            if args.get("include_notes"):
                content["notes"] = list(tenant["notes"])
            return 200, _result(req_id, {
                "content": [{"type": "text", "text": f"{tenant_id} {tenant['status']}"}],
                "structuredContent": content,
                "isError": False,
            })
        if name == "add_tenant_note":
            if set(args) - {"note", "metadata"} or not isinstance(args.get("note"), str):
                return 200, _error(req_id, -32602, "Invalid arguments")
            tenant["notes"].append(args["note"])
            return 200, _result(req_id, {
                "content": [{"type": "text", "text": "note added"}],
                "structuredContent": {"tenant_id": tenant_id, "note_count": len(tenant["notes"])},
                "isError": False,
            })
        return 200, _error(req_id, -32602, f"Unknown tool: {name}")
    return 200, _error(req_id, -32601, "Method not found")

"""Multi-tenant MCP Streamable HTTP JSON-RPC 2.0 handler."""

from __future__ import annotations

from typing import Any

PROTOCOL_VERSION = "2025-06-18"

TENANT_DATA: dict[str, dict[str, Any]] = {
    "alpha": {
        "tenant_id": "alpha",
        "plan": "enterprise",
        "region": "us-west-2",
        "status": "healthy",
        "deployments": [
            {"id": "dep-alpha-01", "service": "ledger-sync", "version": "2.4.1", "state": "running"},
            {"id": "dep-alpha-02", "service": "audit-worker", "version": "1.9.0", "state": "running"},
        ],
        "webhook_key_version": 3,
    },
    "alpha-admin": {
        "tenant_id": "alpha-admin",
        "plan": "internal-control",
        "region": "us-west-2",
        "status": "healthy",
        "deployments": [
            {"id": "dep-alpha-admin-01", "service": "control-plane", "version": "4.0.0", "state": "running"},
        ],
        "webhook_key_version": 7,
    },
    "beta": {
        "tenant_id": "beta",
        "plan": "growth",
        "region": "eu-central-1",
        "status": "healthy",
        "deployments": [
            {"id": "dep-beta-01", "service": "invoice-router", "version": "3.1.2", "state": "running"},
        ],
        "webhook_key_version": 1,
    },
}

TOOLS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "get_tenant_status",
        "title": "Get Tenant Status",
        "description": "Read the current health status, plan tier, and deployment region for the authenticated tenant.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_summary": {
                    "type": "boolean",
                    "description": "Include deployment count in the status response.",
                }
            },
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
        "name": "list_tenant_deployments",
        "title": "List Tenant Deployments",
        "description": "List active service deployments for the authenticated tenant with optional state filtering.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filters": {
                    "type": "object",
                    "description": "Optional deployment filter criteria.",
                    "properties": {
                        "state": {
                            "type": "string",
                            "enum": ["running", "paused", "degraded"],
                            "description": "Filter deployments by lifecycle state.",
                        }
                    },
                    "additionalProperties": False,
                }
            },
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
        "name": "rotate_tenant_webhook_key",
        "title": "Rotate Tenant Webhook Key",
        "description": "Increment the webhook signing key version for the authenticated tenant.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Audit log reason for rotating the webhook signing key.",
                }
            },
            "required": ["reason"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
    },
]


def required_scope_for_rpc(payload: dict[str, Any]) -> str | None:
    """Return the required OAuth scope for an MCP JSON-RPC request."""
    method = payload.get("method")
    if method == "tools/call":
        params = payload.get("params") or {}
        if isinstance(params, dict) and params.get("name") == "rotate_tenant_webhook_key":
            return "mcp:write"
    return "mcp:read"


def handle_mcp_rpc(
    tenant_id: str,
    payload: dict[str, Any],
    state: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Process one MCP JSON-RPC 2.0 request for a validated tenant."""
    req_id = payload.get("id")
    method = payload.get("method")
    params = payload.get("params") if isinstance(payload.get("params"), dict) else {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": "acme-cloud-tenant-mcp",
                    "version": "1.0.0",
                },
            },
        }

    if method == "notifications/initialized":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": TOOLS_CATALOG},
        }

    if method == "tools/call":
        tool_name = params.get("name")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        tenant = state[tenant_id]

        if tool_name == "get_tenant_status":
            result_data: dict[str, Any] = {
                "tenant_id": tenant["tenant_id"],
                "plan": tenant["plan"],
                "region": tenant["region"],
                "status": tenant["status"],
            }
            if arguments.get("include_summary"):
                result_data["deployment_count"] = len(tenant["deployments"])
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": str(result_data)}],
                    "structuredContent": result_data,
                    "isError": False,
                },
            }

        if tool_name == "list_tenant_deployments":
            filters = arguments.get("filters") if isinstance(arguments.get("filters"), dict) else {}
            state_filter = filters.get("state")
            items = [
                d for d in tenant["deployments"]
                if not state_filter or d["state"] == state_filter
            ]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"{len(items)} deployments"}],
                    "structuredContent": {"tenant_id": tenant_id, "deployments": items},
                    "isError": False,
                },
            }

        if tool_name == "rotate_tenant_webhook_key":
            reason = str(arguments.get("reason", "")).strip()
            if not reason:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "reason is required"},
                }
            tenant["webhook_key_version"] += 1
            out = {
                "tenant_id": tenant_id,
                "webhook_key_version": tenant["webhook_key_version"],
                "reason": reason,
            }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Rotated key to v{out['webhook_key_version']}"}],
                    "structuredContent": out,
                    "isError": False,
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }

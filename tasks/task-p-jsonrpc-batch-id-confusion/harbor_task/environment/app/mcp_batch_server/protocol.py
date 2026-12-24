"""JSON-RPC 2.0 and MCP method dispatch helpers."""

from __future__ import annotations

from typing import Any, Mapping

from .metrics import MetricsCollector
from .tools import InvalidParamsError, ToolRegistry

JSONRPC_VERSION = "2.0"
MCP_PROTOCOL_VERSION = "2025-03-26"

ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603


def make_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": JSONRPC_VERSION, "id": req_id, "error": err}


def make_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": JSONRPC_VERSION, "id": req_id, "result": result}


def is_notification(item: dict[str, Any]) -> bool:
    """Return True if a JSON-RPC request object is a notification.

    BUG (starter): uses truthiness of item.get('id'), so id=0 and id=''
    are misclassified as notifications.
    """
    return not item.get("id")


async def execute_method(
    item: dict[str, Any],
    tools: ToolRegistry,
    metrics: MetricsCollector,
    headers: Mapping[str, str],
) -> tuple[bool, Any]:
    """Execute one validated JSON-RPC method.

    Returns (ok, payload_or_error_tuple).
    """
    method = item.get("method")
    params = item.get("params")

    if method == "initialize":
        return True, {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "mcp-batch-server", "version": "0.1.0"},
        }

    if method == "ping":
        return True, {"pong": True}

    if method == "tools/list":
        return True, {"tools": tools.list_tools()}

    if method == "tools/call":
        if not isinstance(params, dict):
            return False, (ERR_INVALID_PARAMS, "params must be an object")
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not name:
            return False, (ERR_INVALID_PARAMS, "params.name must be a non-empty string")
        metrics.record_tool_call(headers)
        try:
            res = await tools.call_tool(name, arguments)
            return True, res
        except KeyError:
            return False, (ERR_INVALID_PARAMS, f"Unknown tool: {name}")
        except InvalidParamsError as exc:
            return False, (ERR_INVALID_PARAMS, str(exc))

    if method == "notifications/initialized":
        metrics.record_notification(headers)
        return True, {"acknowledged": True}

    if method == "notifications/audit":
        if not isinstance(params, dict):
            return False, (ERR_INVALID_PARAMS, "params must be an object")
        event_type = params.get("event_type")
        tag = params.get("tag")
        if not isinstance(event_type, str) or not event_type or not isinstance(tag, str) or not tag:
            return False, (ERR_INVALID_PARAMS, "notifications/audit requires event_type and tag strings")
        metrics.record_notification(headers)
        res = tools.record_audit_sync(event_type, tag)
        return True, res

    return False, (ERR_METHOD_NOT_FOUND, f"Method not found: {method}")

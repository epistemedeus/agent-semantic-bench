#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"

cat > "${APP_DIR}/mcp_batch_server/metrics.py" <<'EOF'
"""Request metrics collector for the MCP batch server."""

from __future__ import annotations

from typing import Mapping


def is_qa_request(headers: Mapping[str, str]) -> bool:
    """Return True when the request carries X-Pilot-QA: 1 (case-insensitive)."""
    for key, value in headers.items():
        if key.strip().lower() == "x-pilot-qa" and value.strip() == "1":
            return True
    return False


class MetricsCollector:
    """Tracks external HTTP and JSON-RPC counters exposed at GET /api/metrics."""

    def __init__(self) -> None:
        self.total_requests: int = 0
        self.batch_requests: int = 0
        self.single_requests: int = 0
        self.tool_calls: int = 0
        self.error_responses: int = 0
        self.notifications_processed: int = 0
        self.sse_responses: int = 0

    def record_http_request(self, headers: Mapping[str, str], *, is_batch: bool, is_sse: bool) -> None:
        if is_qa_request(headers):
            return
        self.total_requests += 1
        if is_batch:
            self.batch_requests += 1
        else:
            self.single_requests += 1
        if is_sse:
            self.sse_responses += 1

    def record_tool_call(self, headers: Mapping[str, str]) -> None:
        if is_qa_request(headers):
            return
        self.tool_calls += 1

    def record_error(self, headers: Mapping[str, str]) -> None:
        if is_qa_request(headers):
            return
        self.error_responses += 1

    def record_notification(self, headers: Mapping[str, str]) -> None:
        if is_qa_request(headers):
            return
        self.notifications_processed += 1

    def snapshot(self) -> dict[str, int]:
        return {
            "total_requests": self.total_requests,
            "batch_requests": self.batch_requests,
            "single_requests": self.single_requests,
            "tool_calls": self.tool_calls,
            "error_responses": self.error_responses,
            "notifications_processed": self.notifications_processed,
            "sse_responses": self.sse_responses,
        }
EOF

cat > "${APP_DIR}/mcp_batch_server/protocol.py" <<'EOF'
"""JSON-RPC 2.0 and MCP method dispatch helpers."""

from __future__ import annotations

import math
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


def is_valid_id(value: Any) -> bool:
    """Return True if value is a valid JSON-RPC 2.0 id (string, finite number, or null)."""
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, (str, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return False


def is_notification(item: dict[str, Any]) -> bool:
    """Return True strictly when the id member is absent."""
    return "id" not in item


def validate_jsonrpc_object(item: Any) -> tuple[bool, Any, dict[str, Any] | None]:
    """Validate one JSON-RPC 2.0 request object."""
    if not isinstance(item, dict):
        return False, None, make_error(None, ERR_INVALID_REQUEST, "Invalid Request: expected JSON object")

    has_id = "id" in item
    raw_id = item.get("id") if has_id else None
    if has_id and not is_valid_id(raw_id):
        return False, None, make_error(None, ERR_INVALID_REQUEST, "Invalid Request: id must be string, number, or null")

    safe_id = raw_id if has_id else None

    if item.get("jsonrpc") != JSONRPC_VERSION:
        return False, safe_id, make_error(safe_id, ERR_INVALID_REQUEST, "Invalid Request: jsonrpc must be 2.0")

    method = item.get("method")
    if not isinstance(method, str) or not method:
        return False, safe_id, make_error(safe_id, ERR_INVALID_REQUEST, "Invalid Request: method must be a non-empty string")

    if "params" in item and item["params"] is not None and not isinstance(item["params"], (dict, list)):
        return False, safe_id, make_error(safe_id, ERR_INVALID_REQUEST, "Invalid Request: params must be an object or array")

    return True, safe_id, None


async def execute_method(
    item: dict[str, Any],
    tools: ToolRegistry,
    metrics: MetricsCollector,
    headers: Mapping[str, str],
) -> tuple[bool, Any]:
    """Execute one validated JSON-RPC method."""
    method = item["method"]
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
EOF

cat > "${APP_DIR}/mcp_batch_server/batch.py" <<'EOF'
"""JSON-RPC 2.0 single and batch dispatcher with strict per-request ID binding."""

from __future__ import annotations

import asyncio
from typing import Any, Mapping

from .metrics import MetricsCollector
from .protocol import (
    ERR_INVALID_REQUEST,
    execute_method,
    is_notification,
    make_error,
    make_result,
    validate_jsonrpc_object,
)
from .tools import ToolRegistry


class BatchDispatcher:
    """Stateless async dispatcher for single and batch JSON-RPC 2.0 requests."""

    def __init__(self, tools: ToolRegistry, metrics: MetricsCollector) -> None:
        self.tools = tools
        self.metrics = metrics

    async def _process_item(
        self,
        item: Any,
        headers: Mapping[str, str],
    ) -> tuple[bool, dict[str, Any] | None]:
        """Process one JSON-RPC item with its own local immutable request ID."""
        valid, local_id, err_obj = validate_jsonrpc_object(item)
        if not valid:
            self.metrics.record_error(headers)
            return False, err_obj

        assert isinstance(item, dict)
        notification = is_notification(item)
        ok, payload = await execute_method(item, self.tools, self.metrics, headers)

        if notification:
            return True, None

        if ok:
            return True, make_result(local_id, payload)

        code, msg = payload
        self.metrics.record_error(headers)
        return True, make_error(local_id, code, msg)

    async def dispatch_single(
        self,
        item: Any,
        headers: Mapping[str, str],
    ) -> tuple[int, dict[str, Any] | None]:
        valid, resp = await self._process_item(item, headers)
        if not valid:
            return 400, resp
        if resp is None:
            return 202, None
        return 200, resp

    async def dispatch_batch(
        self,
        items: list[Any],
        headers: Mapping[str, str],
    ) -> tuple[int, list[dict[str, Any]] | dict[str, Any] | None]:
        if len(items) == 0:
            self.metrics.record_error(headers)
            return 400, make_error(None, ERR_INVALID_REQUEST, "Invalid Request: empty batch")

        outcomes = await asyncio.gather(*(self._process_item(item, headers) for item in items))
        responses = [resp for _valid, resp in outcomes if resp is not None]

        if len(responses) == 0:
            return 202, None

        return 200, responses
EOF

cat > "${APP_DIR}/mcp_batch_server/sse.py" <<'EOF'
"""Streamable HTTP SSE response formatting."""

from __future__ import annotations

import json
from typing import Any


def format_sse_frames(payload: dict[str, Any] | list[dict[str, Any]]) -> bytes:
    """Serialize one or more JSON-RPC responses as WHATWG SSE event: message frames."""
    items = payload if isinstance(payload, list) else [payload]
    chunks: list[str] = []
    for seq, item in enumerate(items, start=1):
        encoded = json.dumps(item, separators=(",", ":"))
        chunks.append(f"id: {seq}\nevent: message\ndata: {encoded}\n\n")
    return "".join(chunks).encode("utf-8")
EOF

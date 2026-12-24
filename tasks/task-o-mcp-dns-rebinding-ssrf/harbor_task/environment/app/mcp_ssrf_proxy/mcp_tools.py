"""MCP JSON-RPC 2.0 tool definitions and dispatcher."""

from __future__ import annotations

import json
from typing import Any

from .config import ProxyConfig
from .errors import ProxyError, SsrfBlockedError
from .fetcher import ProxyFetcher
from .metrics import MetricsStore
from .resolver import DnsResolver
from .validator import validate_url

SERVER_INFO = {
    "name": "mcp-ssrf-proxy",
    "version": "1.0.0",
}

PROTOCOL_VERSION = "2025-03-26"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "fetch_remote_resource",
        "title": "Fetch Remote Resource",
        "description": "Fetch an HTTP or HTTPS resource through the SSRF-hardened proxy and return status, headers, final URL, and body text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Target HTTP or HTTPS URL to fetch.",
                },
                "method": {
                    "type": "string",
                    "enum": ["GET", "HEAD"],
                    "description": "HTTP method for the upstream request.",
                },
                "follow_redirects": {
                    "type": "boolean",
                    "description": "Whether to follow HTTP redirects.",
                },
            },
            "required": ["url"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": True,
        },
    },
    {
        "name": "inspect_url_policy",
        "title": "Inspect URL Policy",
        "description": "Validate a target URL against scheme, authority, and DNS IP rules without sending an upstream HTTP request.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Target URL to evaluate against SSRF policy.",
                },
            },
            "required": ["url"],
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
        "name": "proxy_policy_status",
        "title": "Proxy Policy Status",
        "description": "Return active proxy limits including maximum redirect hops and response byte cap.",
        "inputSchema": {
            "type": "object",
            "properties": {},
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


class McpDispatcher:
    """Handles MCP JSON-RPC 2.0 requests."""

    def __init__(
        self,
        config: ProxyConfig,
        resolver: DnsResolver,
        fetcher: ProxyFetcher,
        metrics: MetricsStore,
    ) -> None:
        self._config = config
        self._resolver = resolver
        self._fetcher = fetcher
        self._metrics = metrics

    def handle_jsonrpc(self, payload: dict[str, Any], is_qa: bool = False) -> dict[str, Any]:
        req_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params") or {}

        if payload.get("jsonrpc") != "2.0" or not isinstance(method, str):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"},
            }

        self._metrics.record_mcp_call(is_qa=is_qa)

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                },
            }

        if method == "notifications/initialized":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

        if method == "tools/call":
            if not isinstance(params, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "params must be an object"},
                }
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "arguments must be an object"},
                }
            return self._call_tool(req_id, str(tool_name), arguments, is_qa=is_qa)

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _tool_result(
        self,
        req_id: Any,
        data: dict[str, Any],
        is_error: bool = False,
    ) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "isError": is_error,
                "content": [{"type": "text", "text": json.dumps(data, sort_keys=True)}],
                "structuredContent": data,
            },
        }

    def _call_tool(
        self,
        req_id: Any,
        tool_name: str,
        arguments: dict[str, Any],
        is_qa: bool = False,
    ) -> dict[str, Any]:
        if tool_name == "proxy_policy_status":
            return self._tool_result(
                req_id,
                {
                    "ok": True,
                    "max_redirects": self._config.max_redirects,
                    "max_response_bytes": self._config.max_response_bytes,
                    "request_timeout_sec": self._config.request_timeout_sec,
                    "allowed_schemes": ["http", "https"],
                },
            )

        if tool_name == "inspect_url_policy":
            url = arguments.get("url", "")
            try:
                target = validate_url(url, self._resolver)
                return self._tool_result(
                    req_id,
                    {
                        "ok": True,
                        "allowed": True,
                        "scheme": target.scheme,
                        "hostname": target.hostname,
                        "port": target.port,
                        "pinned_ip": target.pinned_ip,
                    },
                )
            except ProxyError as exc:
                if isinstance(exc, SsrfBlockedError):
                    self._metrics.record_ssrf_blocked(is_qa=is_qa)
                return self._tool_result(req_id, exc.to_dict(), is_error=True)

        if tool_name == "fetch_remote_resource":
            url = arguments.get("url", "")
            method = str(arguments.get("method", "GET"))
            follow_redirects = bool(arguments.get("follow_redirects", True))
            self._metrics.record_fetch(is_qa=is_qa)
            try:
                res = self._fetcher.fetch(
                    url=url,
                    method=method,
                    follow_redirects=follow_redirects,
                    is_qa=is_qa,
                )
                return self._tool_result(
                    req_id,
                    {
                        "ok": True,
                        "status": res.status,
                        "final_url": res.final_url,
                        "dialed_ip": res.dialed_ip,
                        "headers": res.headers,
                        "body": res.body_text,
                        "redirects_followed": res.redirects_followed,
                    },
                )
            except ProxyError as exc:
                if isinstance(exc, SsrfBlockedError):
                    self._metrics.record_ssrf_blocked(is_qa=is_qa)
                return self._tool_result(req_id, exc.to_dict(), is_error=True)

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32602, "message": f"Unknown tool: {tool_name}"},
        }

"""HTTP server wiring for multi-tenant OAuth 2.0 PRM + MCP."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from typing import Any

from .mcp_server import TENANT_DATA, handle_mcp_rpc, required_scope_for_rpc
from .metrics import MetricsRegistry
from .prm import (
    WELL_KNOWN_AS_PATH,
    WELL_KNOWN_PRM_PREFIX,
    build_as_metadata,
    build_prm_document,
    build_www_authenticate,
    parse_prm_tenant_path,
)
from .proxy_origin import PathValidationError, canonicalize_request_path, resolve_external_context
from .tokens import verify_bearer_token


@dataclass(frozen=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 0
    issuer: str = "https://auth.acme-cloud.example"
    signing_secret: str = "dev-signing-secret-change-me"
    trusted_proxy_secret: str = "proxy-shared-secret-991"


class PRMOriginHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.metrics = MetricsRegistry()
        self.tenant_state = copy.deepcopy(TENANT_DATA)
        self.known_tenants = set(self.tenant_state.keys())
        super().__init__((config.host, config.port), PRMOriginRequestHandler)


class PRMOriginRequestHandler(BaseHTTPRequestHandler):
    server: PRMOriginHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _default_host(self) -> str:
        host, port = self.server.server_address[:2]
        return f"{host}:{port}"

    def _parse_tenant_endpoint(self, path: str) -> tuple[str, str] | None:
        """Return (tenant_id, matched_path) if path targets /tenants/<id>."""
        # BUG: Does not reject traversal or canonicalize trailing slashes consistently.
        parts = [p for p in path.split("/") if p]
        if len(parts) == 2 and parts[0] == "tenants" and parts[1] in self.server.known_tenants:
            return parts[1], path
        return None

    def do_GET(self) -> None:
        headers = {k: v for k, v in self.headers.items()}
        try:
            path = canonicalize_request_path(self.path)
        except PathValidationError as exc:
            self._send_json(400, {"error": "invalid_request", "message": str(exc)})
            return

        if path == "/healthz":
            self.server.metrics.record_request("/healthz", headers)
            self._send_json(200, {"status": "ok", "check": "healthz"})
            return

        if path == "/readyz":
            self.server.metrics.record_request("/readyz", headers)
            self._send_json(200, {"status": "ready", "check": "readyz"})
            return

        if path == "/api/metrics":
            self._send_json(200, self.server.metrics.snapshot())
            return

        self.server.metrics.record_request(path, headers)
        ctx = resolve_external_context(
            headers=headers,
            default_host=self._default_host(),
            default_scheme="http",
            trusted_proxy_secret=self.server.config.trusted_proxy_secret,
        )

        if path == WELL_KNOWN_AS_PATH:
            self._send_json(200, build_as_metadata(self.server.config.issuer))
            return

        if path == WELL_KNOWN_PRM_PREFIX or path == f"{WELL_KNOWN_PRM_PREFIX}/":
            doc = build_prm_document(ctx, "/tenants/alpha", self.server.config.issuer)
            self._send_json(200, doc)
            return

        if path.startswith(WELL_KNOWN_PRM_PREFIX):
            tenant_path = parse_prm_tenant_path(path, ctx, self.server.known_tenants)
            if tenant_path is None:
                self._send_json(404, {"error": "not_found", "message": "Protected resource metadata not found"})
                return
            doc = build_prm_document(ctx, tenant_path, self.server.config.issuer)
            self._send_json(200, doc)
            return

        self._send_json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        headers = {k: v for k, v in self.headers.items()}
        try:
            path = canonicalize_request_path(self.path)
        except PathValidationError as exc:
            self._send_json(400, {"error": "invalid_request", "message": str(exc)})
            return

        self.server.metrics.record_request(path, headers)
        ctx = resolve_external_context(
            headers=headers,
            default_host=self._default_host(),
            default_scheme="http",
            trusted_proxy_secret=self.server.config.trusted_proxy_secret,
        )

        parsed_tenant = self._parse_tenant_endpoint(path)
        if parsed_tenant is None:
            self._send_json(404, {"error": "not_found", "message": "Unknown MCP tenant endpoint"})
            return

        tenant_id, tenant_path = parsed_tenant

        content_length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(content_length) if content_length > 0 else b"{}"
        try:
            rpc_payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "invalid_request", "message": "Invalid JSON body"})
            return

        if not isinstance(rpc_payload, dict):
            self._send_json(400, {"error": "invalid_request", "message": "JSON-RPC payload must be an object"})
            return

        auth_header = self.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            www = build_www_authenticate(
                ctx,
                tenant_path,
                error="invalid_token",
                error_description="Missing bearer token",
            )
            self._send_json(
                401,
                {"error": "unauthorized", "message": "Bearer token required"},
                extra_headers={"WWW-Authenticate": www},
            )
            return

        token = auth_header[len("Bearer "):].strip()
        expected_resource = ctx.resource_uri(tenant_path)
        req_scope = required_scope_for_rpc(rpc_payload)
        verification = verify_bearer_token(
            token=token,
            signing_secret=self.server.config.signing_secret,
            expected_issuer=self.server.config.issuer,
            expected_resource=expected_resource,
            expected_tenant=tenant_id,
            required_scope=req_scope,
        )
        if not verification.ok:
            www = build_www_authenticate(
                ctx,
                tenant_path,
                error=verification.error,
                error_description=verification.error_description,
            )
            self._send_json(
                verification.status_code,
                {"error": verification.error or "invalid_token", "message": verification.error_description or ""},
                extra_headers={"WWW-Authenticate": www},
            )
            return

        response_payload = handle_mcp_rpc(tenant_id, rpc_payload, self.server.tenant_state)
        self._send_json(200, response_payload)


def create_server(config: ServerConfig | None = None) -> PRMOriginHTTPServer:
    return PRMOriginHTTPServer(config or ServerConfig())

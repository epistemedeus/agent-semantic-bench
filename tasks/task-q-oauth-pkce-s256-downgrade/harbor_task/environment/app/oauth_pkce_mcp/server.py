"""HTTP routing for the OAuth 2.1 authorization server and MCP resource servers."""

from __future__ import annotations

from dataclasses import dataclass, field
import copy
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .mcp_server import TENANT_DATA, handle_mcp_rpc, required_scope_for_rpc
from .metrics import MetricsRegistry
from .oauth import AuthorizationStore, RESOURCE_ALLOWLIST, as_metadata, handle_authorize, handle_token
from .tokens import verify_token

ENDPOINT_RESOURCES: dict[str, str] = {f"/mcp/{tenant}": res for res, tenant in RESOURCE_ALLOWLIST.items()}
PRM_PREFIX = "/.well-known/oauth-protected-resource"


@dataclass
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    issuer: str = "https://auth.example"
    signing_secret: str = "dev-signing-secret-change-me"
    code_ttl: int = 300
    token_ttl: int = 3600


class OAuthPKCEHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, config: ServerConfig) -> None:
        super().__init__((config.host, config.port), OAuthPKCEHandler)
        self.config = config
        self.metrics = MetricsRegistry()
        self.codes = AuthorizationStore()
        self.tenant_state = copy.deepcopy(TENANT_DATA)


def _first(values: dict[str, list[str]]) -> dict[str, str]:
    return {k: v[0] for k, v in values.items() if v}


class OAuthPKCEHandler(BaseHTTPRequestHandler):
    server: OAuthPKCEHTTPServer
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send(self, status: int, body: Any, extra: dict[str, str] | None = None) -> None:
        if body is None:
            data = b""
        elif isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
        else:
            data = str(body).encode("utf-8")
        self.send_response(status)
        if data:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _record(self, route: str) -> None:
        self.server.metrics.record_request(route, self.headers)

    def do_GET(self) -> None:  # noqa: N802
        parts = urlsplit(self.path)
        path = parts.path
        if path != "/api/metrics":
            self._record(path)
        cfg = self.server.config
        if path == "/healthz":
            self._send(200, {"status": "ok"})
            return
        if path == "/api/metrics":
            self._send(200, self.server.metrics.snapshot())
            return
        if path == "/.well-known/oauth-authorization-server":
            self._send(200, as_metadata(cfg.issuer))
            return
        if path == "/oauth/authorize":
            status, body, extra = handle_authorize(_first(parse_qs(parts.query, keep_blank_values=True)), self.server.codes)
            self._send(status, body, extra)
            return
        if path.startswith(PRM_PREFIX + "/"):
            endpoint = path[len(PRM_PREFIX):]
            resource = ENDPOINT_RESOURCES.get(endpoint)
            if resource is None:
                self._send(404, {"error": "not_found"})
                return
            self._send(200, {
                "resource": resource,
                "authorization_servers": [cfg.issuer],
                "scopes_supported": ["mcp:read", "mcp:write"],
                "bearer_methods_supported": ["header"],
            })
            return
        self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        parts = urlsplit(self.path)
        path = parts.path
        self._record(path)
        cfg = self.server.config
        raw = self._read_body()
        if path == "/oauth/token":
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype == "application/json":
                try:
                    data = json.loads(raw.decode("utf-8") or "{}")
                except Exception:
                    self._send(400, {"error": "invalid_request"})
                    return
                params = {k: str(v) for k, v in data.items()} if isinstance(data, dict) else {}
            else:
                params = _first(parse_qs(raw.decode("utf-8"), keep_blank_values=True))
            status, body, extra = handle_token(
                params,
                self.server.codes,
                issuer=cfg.issuer,
                signing_secret=cfg.signing_secret,
                code_ttl=cfg.code_ttl,
                token_ttl=cfg.token_ttl,
            )
            self._send(status, body, extra)
            return
        if path in ENDPOINT_RESOURCES:
            self._handle_mcp(path, raw)
            return
        self._send(404, {"error": "not_found"})

    def _www(self, endpoint: str, error: str | None, description: str | None) -> str:
        resource = ENDPOINT_RESOURCES[endpoint]
        origin = resource[: -len("/mcp")] if resource.endswith("/mcp") else resource
        value = f'Bearer realm="mcp", resource_metadata="{origin}{PRM_PREFIX}{endpoint}"'
        if error:
            value += f', error="{error}"'
        if description:
            value += f', error_description="{description}"'
        return value

    def _handle_mcp(self, endpoint: str, raw: bytes) -> None:
        try:
            payload = json.loads(raw.decode("utf-8") or "null")
        except Exception:
            self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            return
        auth = self.headers.get("Authorization") or ""
        if not auth.startswith("Bearer ") or not auth[7:].strip():
            self._send(401, {"error": "unauthorized"}, {"WWW-Authenticate": self._www(endpoint, None, None)})
            return
        token = auth[7:].strip()
        cfg = self.server.config
        check = verify_token(
            token,
            signing_secret=cfg.signing_secret,
            expected_issuer=cfg.issuer,
            expected_audience=ENDPOINT_RESOURCES[endpoint],
            required_scope=required_scope_for_rpc(payload) if isinstance(payload, dict) else "mcp:read",
        )
        if not check.ok:
            self._send(
                check.status_code,
                {"error": check.error, "error_description": check.description},
                {"WWW-Authenticate": self._www(endpoint, check.error, check.description)},
            )
            return
        tenant = endpoint.rsplit("/", 1)[1]
        status, body = handle_mcp_rpc(tenant, payload, self.server.tenant_state)
        self._send(status, body)


def create_server(config: ServerConfig | None = None) -> OAuthPKCEHTTPServer:
    return OAuthPKCEHTTPServer(config or ServerConfig())

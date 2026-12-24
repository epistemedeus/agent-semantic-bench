"""HTTP server wiring PRM, DCR, Token issuance, and MCP JSON-RPC endpoints."""

from __future__ import annotations

import json
import posixpath
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from .auth import TokenService
from .dcr import ClientRegistry
from .mcp_server import McpService
from .prm import build_prm_document, matches_prm_request_path, resource_metadata_url


class OAuthMcpApplication:
    """Container holding OAuth 2.1 and MCP service state."""

    def __init__(
        self,
        issuer: str = "https://auth.example.test",
        resource_uri: str = "https://api.example.test/mcp",
        signing_key: bytes = b"dev-signing-key-change-me",
    ) -> None:
        self.issuer = issuer.rstrip("/")
        self.resource_uri = resource_uri
        self.resource_path = urlsplit(resource_uri).path or "/"
        self.clients = ClientRegistry()
        self.tokens = TokenService(issuer=self.issuer, resource_uri=resource_uri, signing_key=signing_key)
        self.mcp = McpService()


def make_handler(app: OAuthMcpApplication) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(
            self,
            status: int,
            payload: dict[str, Any],
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any] | None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b""
            if not raw:
                return {}
            ctype = self.headers.get("Content-Type", "")
            if "application/x-www-form-urlencoded" in ctype:
                parsed = parse_qs(raw.decode("utf-8"), keep_blank_values=True)
                return {k: v[0] if v else "" for k, v in parsed.items()}
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception:
                return None
            return data if isinstance(data, dict) else None

        def _normalized_path(self) -> str:
            raw_path = urlsplit(self.path).path
            return posixpath.normpath(unquote(raw_path))

        def do_GET(self) -> None:  # noqa: N802
            norm_path = self._normalized_path()
            if norm_path == "/healthz":
                self._send_json(200, {"status": "ok"})
                return

            if matches_prm_request_path(norm_path, app.resource_uri):
                doc = build_prm_document(app.resource_uri, app.issuer)
                self._send_json(200, doc)
                return

            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            norm_path = self._normalized_path()
            body = self._read_json_body()
            if body is None:
                self._send_json(400, {"error": "invalid_request", "error_description": "malformed body"})
                return

            if norm_path == "/oauth/register":
                try:
                    result = app.clients.register(body)
                except ValueError as exc:
                    err_code = "invalid_scope" if "scope" in str(exc) else "invalid_client_metadata"
                    self._send_json(400, {"error": err_code, "error_description": str(exc)})
                    return
                self._send_json(201, result)
                return

            if norm_path == "/oauth/token":
                grant_type = body.get("grant_type")
                if grant_type != "client_credentials":
                    self._send_json(400, {"error": "unsupported_grant_type"})
                    return
                client_id = str(body.get("client_id", ""))
                client_secret = str(body.get("client_secret", ""))
                client = app.clients.authenticate(client_id, client_secret)
                if client is None:
                    self._send_json(401, {"error": "invalid_client"})
                    return
                resource = body.get("resource")
                scope = body.get("scope")
                try:
                    token_resp = app.tokens.issue_token(
                        client=client,
                        requested_resource=resource if isinstance(resource, str) else "",
                        requested_scope=scope if isinstance(scope, str) else None,
                    )
                except ValueError as exc:
                    msg = str(exc)
                    err = "invalid_target" if "invalid_target" in msg else "invalid_scope"
                    self._send_json(400, {"error": err, "error_description": msg})
                    return
                self._send_json(200, token_resp)
                return

            if norm_path.rstrip("/") == app.resource_path.rstrip("/"):
                try:
                    claims = app.tokens.verify_bearer(self.headers.get("Authorization"))
                except PermissionError as exc:
                    meta_url = resource_metadata_url(app.resource_uri)
                    self._send_json(
                        401,
                        {"error": "invalid_token", "error_description": str(exc)},
                        extra_headers={"WWW-Authenticate": f'Bearer resource_metadata="{meta_url}"'},
                    )
                    return
                status, resp = app.mcp.handle_jsonrpc(body, claims)
                self._send_json(status, resp)
                return

            self._send_json(404, {"error": "not_found"})

    return Handler


def create_server(
    host: str = "127.0.0.1",
    port: int = 0,
    issuer: str = "https://auth.example.test",
    resource_uri: str = "https://api.example.test/mcp",
    signing_key: bytes = b"dev-signing-key-change-me",
) -> ThreadingHTTPServer:
    app = OAuthMcpApplication(issuer=issuer, resource_uri=resource_uri, signing_key=signing_key)
    return ThreadingHTTPServer((host, port), make_handler(app))

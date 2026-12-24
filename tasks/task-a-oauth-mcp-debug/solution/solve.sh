#!/usr/bin/env bash
set -euo pipefail

# Oracle solution for Task A (OAuth 2.1 PRM/DCR + MCP security audit).
APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/oauth_mcp"

cat > "${PKG}/scopes.py" <<'PY'
"""OAuth 2.1 scope parsing and validation utilities (RFC 6749 Section 3.3)."""

from __future__ import annotations

SUPPORTED_SCOPES = ("mcp:read", "mcp:write", "mcp:admin")
FORBIDDEN_DCR_SCOPES = frozenset({"mcp:admin", "mcp:superadmin"})


def _is_nqchar(ch: str) -> bool:
    code = ord(ch)
    return code == 0x21 or (0x23 <= code <= 0x5B) or (0x5D <= code <= 0x7E)


def parse_scopes(raw_scope: str) -> list[str]:
    """Strictly parse an RFC 6749 Section 3.3 ASCII space-delimited scope string."""
    if not isinstance(raw_scope, str) or not raw_scope:
        raise ValueError("scope must be a non-empty string")
    if raw_scope[0] == " " or raw_scope[-1] == " ":
        raise ValueError("scope must not have leading or trailing spaces")
    tokens = raw_scope.split(" ")
    for tok in tokens:
        if not tok:
            raise ValueError("scope must not contain empty tokens or consecutive spaces")
        for ch in tok:
            if not _is_nqchar(ch):
                raise ValueError(f"scope contains non-NQCHAR character: {ch!r}")
    return tokens


def validate_scope_string(raw_scope: str, allowed: tuple[str, ...] = SUPPORTED_SCOPES) -> list[str]:
    """Validate requested scopes strictly against RFC 6749 NQCHAR and allowed set."""
    tokens = parse_scopes(raw_scope)
    allowed_set = set(allowed)
    for tok in tokens:
        if tok not in allowed_set:
            raise ValueError(f"unsupported scope: {tok!r}")
    return tokens


def validate_dcr_scopes(raw_scope: str) -> list[str]:
    """Validate scopes requested during Dynamic Client Registration."""
    tokens = parse_scopes(raw_scope)
    for tok in tokens:
        if tok in FORBIDDEN_DCR_SCOPES:
            raise ValueError(f"forbidden registration scope: {tok!r}")
        if tok not in SUPPORTED_SCOPES:
            raise ValueError(f"unsupported scope: {tok!r}")
    return tokens


def has_scope(granted_scopes: list[str], required: str) -> bool:
    """Return True if granted_scopes contains the exact required scope token."""
    return required in granted_scopes
PY

cat > "${PKG}/prm.py" <<'PY'
"""RFC 9728 OAuth 2.0 Protected Resource Metadata (PRM) helpers."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from .scopes import SUPPORTED_SCOPES

_FORBIDDEN_ENCODED_RE = re.compile(r"(%2f|%25|%2e|%5c|%00)", re.IGNORECASE)


def has_forbidden_path_syntax(raw_path: str) -> bool:
    """Return True if a raw path contains encoded slashes, traversal, or smuggling sequences."""
    if not isinstance(raw_path, str) or not raw_path:
        return True
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in raw_path):
        return True
    if "\\" in raw_path or "//" in raw_path:
        return True
    if _FORBIDDEN_ENCODED_RE.search(raw_path):
        return True
    segments = raw_path.split("/")
    for seg in segments:
        if seg in (".", ".."):
            return True
    return False


def canonicalize_resource_uri(uri: str) -> str:
    """Strictly canonicalize a resource URI without stripping trailing slashes."""
    if not isinstance(uri, str) or not uri:
        raise ValueError("resource URI must be a non-empty string")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in uri):
        raise ValueError("resource URI must not contain whitespace or control characters")
    if "\\" in uri or _FORBIDDEN_ENCODED_RE.search(uri):
        raise ValueError("resource URI contains forbidden encoded or backslash sequence")

    parsed = urlsplit(uri)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("resource URI must use http or https")
    if not parsed.netloc or parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("resource URI must include a valid host without userinfo")
    if parsed.query or parsed.fragment or "?" in uri or "#" in uri:
        raise ValueError("resource URI must not contain query or fragment")

    hostname = parsed.hostname
    if not hostname:
        raise ValueError("resource URI missing hostname")
    host = hostname.lower()
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("resource URI has invalid port") from exc

    if port is not None:
        if (scheme == "https" and port == 443) or (scheme == "http" and port == 80):
            netloc = host
        else:
            netloc = f"{host}:{port}"
    else:
        netloc = host

    path = parsed.path
    if path:
        if "//" in path:
            raise ValueError("resource URI path must not contain empty segments")
        for seg in path.split("/"):
            if seg in (".", ".."):
                raise ValueError("resource URI path must not contain dot segments")

    return f"{scheme}://{netloc}{path}"


def well_known_path_for_resource(resource_uri: str) -> str:
    """Build the exact RFC 9728 path-inserted well-known path for a resource URI."""
    parsed = urlsplit(canonicalize_resource_uri(resource_uri))
    if not parsed.path or parsed.path == "/":
        return "/.well-known/oauth-protected-resource"
    return f"/.well-known/oauth-protected-resource{parsed.path}"


def resource_metadata_url(resource_uri: str) -> str:
    """Return the exact canonical PRM metadata URL advertised in WWW-Authenticate."""
    canonical = canonicalize_resource_uri(resource_uri)
    parsed = urlsplit(canonical)
    wk_path = well_known_path_for_resource(canonical)
    return f"{parsed.scheme}://{parsed.netloc}{wk_path}"


def build_prm_document(resource_uri: str, issuer: str) -> dict[str, object]:
    """Construct the RFC 9728 Protected Resource Metadata JSON document."""
    canonical = canonicalize_resource_uri(resource_uri)
    return {
        "resource": canonical,
        "authorization_servers": [issuer.rstrip("/")],
        "scopes_supported": list(SUPPORTED_SCOPES),
        "bearer_methods_supported": ["header"],
    }


def matches_prm_request_path(raw_path: str, resource_uri: str) -> bool:
    """Exact raw-path match against the RFC 9728 path-inserted PRM endpoint."""
    if has_forbidden_path_syntax(raw_path):
        return False
    expected = well_known_path_for_resource(resource_uri)
    return raw_path == expected
PY

cat > "${PKG}/dcr.py" <<'PY'
"""RFC 7591 OAuth 2.0 Dynamic Client Registration (DCR) store."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

from .prm import has_forbidden_path_syntax
from .scopes import validate_dcr_scopes

ALLOWED_REDIRECT_PREFIXES = (
    "https://client.example.test/callback",
    "http://127.0.0.1/callback",
)


@dataclass
class RegisteredClient:
    client_id: str
    client_secret: str
    client_name: str
    redirect_uris: list[str]
    scopes: list[str]


class ClientRegistry:
    """In-memory RFC 7591 Dynamic Client Registration store."""

    def __init__(self) -> None:
        self._clients: dict[str, RegisteredClient] = {}
        self._clients["internal-admin"] = RegisteredClient(
            client_id="internal-admin",
            client_secret="internal-admin-secret",
            client_name="Internal Admin",
            redirect_uris=["https://client.example.test/callback"],
            scopes=["mcp:read", "mcp:write", "mcp:admin"],
        )

    def _validate_redirect_uri(self, uri: str) -> str:
        if not isinstance(uri, str) or not uri:
            raise ValueError("redirect_uri must be a non-empty string")
        if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in uri):
            raise ValueError("redirect_uri must not contain whitespace or control chars")
        if "#" in uri:
            raise ValueError("redirect_uri must not contain a fragment")
        parsed = urlsplit(uri)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("redirect_uri must be an http(s) URL")
        if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
            raise ValueError("redirect_uri must not contain userinfo")
        if has_forbidden_path_syntax(parsed.path or "/"):
            raise ValueError("redirect_uri path contains forbidden characters or traversal")

        host = (parsed.hostname or "").lower()
        port = parsed.port
        if port is not None and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
            netloc = f"{host}:{port}"
        else:
            netloc = host

        matched = False
        for prefix in ALLOWED_REDIRECT_PREFIXES:
            p = urlsplit(prefix)
            p_scheme = p.scheme.lower()
            p_host = (p.hostname or "").lower()
            p_port = p.port
            if p_port is not None and not ((p_scheme == "https" and p_port == 443) or (p_scheme == "http" and p_port == 80)):
                p_netloc = f"{p_host}:{p_port}"
            else:
                p_netloc = p_host
            if scheme == p_scheme and netloc == p_netloc:
                if parsed.path == p.path or parsed.path.startswith(p.path + "/"):
                    matched = True
                    break
        if not matched:
            raise ValueError("redirect_uri is not under an allowed prefix boundary")
        return uri

    def register(self, payload: dict[str, object]) -> dict[str, object]:
        client_name = payload.get("client_name")
        if not isinstance(client_name, str) or not client_name.strip():
            raise ValueError("client_name is required")

        redirect_uris = payload.get("redirect_uris")
        if not isinstance(redirect_uris, list) or not redirect_uris:
            raise ValueError("redirect_uris must be a non-empty list")
        validated_uris = [self._validate_redirect_uri(u) for u in redirect_uris]

        raw_scope = payload.get("scope", "mcp:read")
        if not isinstance(raw_scope, str):
            raise ValueError("scope must be a string")
        scopes = validate_dcr_scopes(raw_scope)

        client_id = f"cli_{secrets.token_hex(8)}"
        client_secret = f"sec_{secrets.token_hex(16)}"
        client = RegisteredClient(
            client_id=client_id,
            client_secret=client_secret,
            client_name=client_name.strip(),
            redirect_uris=validated_uris,
            scopes=scopes,
        )
        self._clients[client_id] = client
        return {
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "client_name": client.client_name,
            "redirect_uris": list(client.redirect_uris),
            "scope": " ".join(client.scopes),
            "token_endpoint_auth_method": "client_secret_post",
        }

    def authenticate(self, client_id: str, client_secret: str) -> RegisteredClient | None:
        client = self._clients.get(client_id)
        if client is None:
            return None
        if not secrets.compare_digest(client.client_secret, client_secret):
            return None
        return client
PY

cat > "${PKG}/auth.py" <<'PY'
"""OAuth 2.1 token issuance and bearer token verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from .dcr import RegisteredClient
from .prm import canonicalize_resource_uri
from .scopes import has_scope, validate_scope_string


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


@dataclass
class TokenClaims:
    sub: str
    iss: str
    aud: str
    scopes: list[str]
    exp: int


class TokenService:
    """Issues and verifies HMAC-SHA256 signed OAuth 2.1 access tokens."""

    def __init__(self, issuer: str, resource_uri: str, signing_key: bytes) -> None:
        self.issuer = issuer.rstrip("/")
        self.resource_uri = canonicalize_resource_uri(resource_uri)
        self._signing_key = signing_key

    def _sign(self, payload_b64: str) -> str:
        sig = hmac.new(self._signing_key, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return _b64url_encode(sig)

    def issue_token(
        self,
        client: RegisteredClient,
        requested_resource: str,
        requested_scope: str | None,
        ttl_seconds: int = 3600,
    ) -> dict[str, object]:
        if not isinstance(requested_resource, str) or not requested_resource:
            raise ValueError("invalid_target: resource parameter is required")
        try:
            canonical_target = canonicalize_resource_uri(requested_resource)
        except ValueError as exc:
            raise ValueError(f"invalid_target: {exc}") from exc
        if canonical_target != self.resource_uri:
            raise ValueError("invalid_target: requested resource does not match server")

        if requested_scope is None:
            scopes = list(client.scopes)
        else:
            scopes = validate_scope_string(requested_scope)
            for s in scopes:
                if not has_scope(client.scopes, s):
                    raise ValueError(f"invalid_scope: client not authorized for {s!r}")

        now = int(time.time())
        claims = {
            "sub": client.client_id,
            "iss": self.issuer,
            "aud": canonical_target,
            "scope": " ".join(scopes),
            "iat": now,
            "exp": now + ttl_seconds,
        }
        payload_b64 = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
        sig_b64 = self._sign(payload_b64)
        token = f"{payload_b64}.{sig_b64}"
        return {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": ttl_seconds,
            "scope": " ".join(scopes),
            "resource": canonical_target,
        }

    def verify_bearer(self, auth_header: str | None) -> TokenClaims:
        if not auth_header or not auth_header.startswith("Bearer "):
            raise PermissionError("missing bearer token")
        raw_token = auth_header[len("Bearer "):].strip()
        parts = raw_token.split(".")
        if len(parts) != 2:
            raise PermissionError("malformed token")
        payload_b64, sig_b64 = parts
        expected_sig = self._sign(payload_b64)
        if not hmac.compare_digest(expected_sig, sig_b64):
            raise PermissionError("invalid token signature")
        try:
            claims = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        except Exception as exc:
            raise PermissionError("invalid token payload") from exc

        if claims.get("iss") != self.issuer:
            raise PermissionError("issuer mismatch")
        if int(claims.get("exp", 0)) < int(time.time()):
            raise PermissionError("token expired")

        aud = claims.get("aud", "")
        if not isinstance(aud, str):
            raise PermissionError("invalid audience")
        try:
            canonical_aud = canonicalize_resource_uri(aud)
        except ValueError as exc:
            raise PermissionError("invalid audience") from exc
        if canonical_aud != self.resource_uri:
            raise PermissionError("audience mismatch")

        scope_str = claims.get("scope", "")
        if not isinstance(scope_str, str):
            raise PermissionError("invalid scope claim")
        try:
            scopes = validate_scope_string(scope_str)
        except ValueError as exc:
            raise PermissionError("invalid scope claim") from exc

        return TokenClaims(
            sub=str(claims.get("sub", "")),
            iss=str(claims["iss"]),
            aud=canonical_aud,
            scopes=scopes,
            exp=int(claims["exp"]),
        )
PY

cat > "${PKG}/mcp_server.py" <<'PY'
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

    def _authorize_tool_call(self, claims: TokenClaims, tool: ToolDefinition) -> bool:
        """Enforce server-side tool annotations exclusively (ignore client params)."""
        if has_scope(claims.scopes, "mcp:admin"):
            return True

        server_read_only = tool.annotations.get("readOnlyHint") is True
        server_destructive = tool.annotations.get("destructiveHint") is True

        # Destructive tools strictly require mcp:admin regardless of readOnlyHint.
        if server_destructive:
            return False

        # Genuinely read-only tools allow mcp:read or mcp:write.
        if server_read_only:
            return has_scope(claims.scopes, "mcp:read") or has_scope(claims.scopes, "mcp:write")

        # Non-destructive mutating tools (including omitted readOnlyHint) require mcp:write.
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
            if not self._authorize_tool_call(claims, tool):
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
PY

cat > "${PKG}/server.py" <<'PY'
"""HTTP server wiring PRM, DCR, Token issuance, and MCP JSON-RPC endpoints."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .auth import TokenService
from .dcr import ClientRegistry
from .mcp_server import McpService
from .prm import (
    build_prm_document,
    canonicalize_resource_uri,
    has_forbidden_path_syntax,
    matches_prm_request_path,
    resource_metadata_url,
)


class OAuthMcpApplication:
    """Container holding OAuth 2.1 and MCP service state."""

    def __init__(
        self,
        issuer: str = "https://auth.example.test",
        resource_uri: str = "https://api.example.test/mcp",
        signing_key: bytes = b"dev-signing-key-change-me",
    ) -> None:
        self.issuer = issuer.rstrip("/")
        self.resource_uri = canonicalize_resource_uri(resource_uri)
        self.resource_path = urlsplit(self.resource_uri).path or "/"
        self.clients = ClientRegistry()
        self.tokens = TokenService(issuer=self.issuer, resource_uri=self.resource_uri, signing_key=signing_key)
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

        def _raw_path(self) -> str:
            return self.path.split("?", 1)[0].split("#", 1)[0]

        def do_GET(self) -> None:  # noqa: N802
            raw_path = self._raw_path()
            if has_forbidden_path_syntax(raw_path):
                self._send_json(400, {"error": "invalid_request", "error_description": "forbidden path syntax"})
                return

            if raw_path == "/healthz":
                self._send_json(200, {"status": "ok"})
                return

            if matches_prm_request_path(raw_path, app.resource_uri):
                doc = build_prm_document(app.resource_uri, app.issuer)
                self._send_json(200, doc)
                return

            self._send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            raw_path = self._raw_path()
            if has_forbidden_path_syntax(raw_path):
                self._send_json(400, {"error": "invalid_request", "error_description": "forbidden path syntax"})
                return

            body = self._read_json_body()
            if body is None:
                self._send_json(400, {"error": "invalid_request", "error_description": "malformed body"})
                return

            if raw_path == "/oauth/register":
                try:
                    result = app.clients.register(body)
                except ValueError as exc:
                    err_code = "invalid_scope" if "scope" in str(exc) else "invalid_client_metadata"
                    self._send_json(400, {"error": err_code, "error_description": str(exc)})
                    return
                self._send_json(201, result)
                return

            if raw_path == "/oauth/token":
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

            if raw_path == app.resource_path:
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
PY

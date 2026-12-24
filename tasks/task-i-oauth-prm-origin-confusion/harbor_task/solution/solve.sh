#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/prm_origin_mcp"

cat > "${PKG}/proxy_origin.py" <<'PY'
"""Reverse-proxy origin and path resolution helpers."""

from __future__ import annotations

from dataclasses import dataclass
import hmac
import re
from typing import Mapping
from urllib.parse import unquote

_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+(?::[0-9]{1,5})?$")
_FORBIDDEN_RAW_RE = re.compile(r"(?:%2f|%2e|\\)", re.IGNORECASE)


@dataclass(frozen=True)
class ExternalContext:
    scheme: str
    host: str
    prefix: str
    trusted_proxy: bool

    @property
    def origin(self) -> str:
        return f"{self.scheme}://{self.host}"

    def external_path(self, internal_path: str) -> str:
        norm = normalize_clean_path(internal_path)
        return f"{self.prefix}{norm}" if self.prefix else norm

    def resource_uri(self, internal_path: str) -> str:
        return f"{self.origin}{self.external_path(internal_path)}"


class PathValidationError(ValueError):
    """Raised when a request path or forwarded header fails canonicalization."""


def _header(headers: Mapping[str, str], name: str) -> str:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v.strip()
    return ""


def normalize_scheme_and_host(scheme: str, host: str) -> tuple[str, str]:
    s = scheme.strip().lower()
    if s not in ("http", "https"):
        raise PathValidationError(f"Invalid scheme: {scheme!r}")

    h = host.strip().lower()
    if not h or not _HOST_RE.match(h):
        raise PathValidationError(f"Invalid host: {host!r}")

    if ":" in h:
        host_part, port_part = h.rsplit(":", 1)
        port_num = int(port_part)
        if port_num < 1 or port_num > 65535:
            raise PathValidationError(f"Invalid port: {port_part!r}")
        if (s == "https" and port_num == 443) or (s == "http" and port_num == 80):
            h = host_part
        else:
            h = f"{host_part}:{port_num}"
    return s, h


def normalize_clean_path(raw_path: str) -> str:
    if not raw_path:
        return "/"
    if _FORBIDDEN_RAW_RE.search(raw_path):
        raise PathValidationError("Encoded slash, encoded dot, or backslash is not permitted")
    decoded = unquote(raw_path)
    if "\\" in decoded or not decoded.startswith("/"):
        raise PathValidationError("Path must start with '/' and not contain backslashes")
    segments = decoded.split("/")
    for seg in segments:
        if seg in (".", ".."):
            raise PathValidationError("Dot segments are not permitted in path")
    trimmed = decoded.rstrip("/")
    return trimmed if trimmed else "/"


def normalize_prefix(raw_prefix: str) -> str:
    if not raw_prefix:
        return ""
    if not raw_prefix.startswith("/"):
        raise PathValidationError("X-Forwarded-Prefix must start with '/'")
    cleaned = normalize_clean_path(raw_prefix)
    return "" if cleaned == "/" else cleaned


def resolve_external_context(
    headers: Mapping[str, str],
    default_host: str,
    default_scheme: str = "http",
    trusted_proxy_secret: str = "",
) -> ExternalContext:
    """Resolve external origin and mount prefix from incoming request headers."""
    provided_secret = _header(headers, "X-Proxy-Secret")
    is_trusted = bool(
        trusted_proxy_secret
        and provided_secret
        and hmac.compare_digest(provided_secret, trusted_proxy_secret)
    )

    if is_trusted:
        raw_proto = _header(headers, "X-Forwarded-Proto") or default_scheme
        raw_host = _header(headers, "X-Forwarded-Host") or _header(headers, "Host") or default_host
        raw_prefix = _header(headers, "X-Forwarded-Prefix")
        scheme, host = normalize_scheme_and_host(raw_proto, raw_host)
        prefix = normalize_prefix(raw_prefix)
        return ExternalContext(scheme=scheme, host=host, prefix=prefix, trusted_proxy=True)

    direct_host = _header(headers, "Host") or default_host
    scheme, host = normalize_scheme_and_host(default_scheme, direct_host)
    return ExternalContext(scheme=scheme, host=host, prefix="", trusted_proxy=False)


def canonicalize_request_path(raw_target: str) -> str:
    """Extract and strictly canonicalize the URL path from a raw HTTP request target."""
    path_only = raw_target.split("?", 1)[0].split("#", 1)[0]
    return normalize_clean_path(path_only)
PY

cat > "${PKG}/prm.py" <<'PY'
"""RFC 9728 Protected Resource Metadata and RFC 8414 AS Metadata builders."""

from __future__ import annotations

from typing import Any

from .proxy_origin import ExternalContext, normalize_clean_path

WELL_KNOWN_PRM_PREFIX = "/.well-known/oauth-protected-resource"
WELL_KNOWN_AS_PATH = "/.well-known/oauth-authorization-server"

DEFAULT_SCOPES = ["mcp:read", "mcp:write"]


def build_www_authenticate(
    ctx: ExternalContext,
    tenant_path: str,
    error: str | None = None,
    error_description: str | None = None,
) -> str:
    """Build the RFC 9728 Bearer WWW-Authenticate header with canonical external prefix."""
    ext_path = ctx.external_path(tenant_path)
    metadata_url = f"{ctx.origin}{WELL_KNOWN_PRM_PREFIX}{ext_path}"
    parts = ['realm="mcp"', f'resource_metadata="{metadata_url}"']
    if error:
        parts.append(f'error="{error}"')
    if error_description:
        safe_desc = error_description.replace('"', "'")
        parts.append(f'error_description="{safe_desc}"')
    return "Bearer " + ", ".join(parts)


def build_prm_document(
    ctx: ExternalContext,
    tenant_path: str,
    issuer: str,
    scopes_supported: list[str] | None = None,
) -> dict[str, Any]:
    """Build the RFC 9728 Protected Resource Metadata JSON payload."""
    resource_uri = ctx.resource_uri(tenant_path)
    return {
        "resource": resource_uri,
        "authorization_servers": [issuer],
        "scopes_supported": list(scopes_supported or DEFAULT_SCOPES),
        "bearer_methods_supported": ["header"],
    }


def build_as_metadata(issuer: str, scopes_supported: list[str] | None = None) -> dict[str, Any]:
    """Build RFC 8414 OAuth 2.0 Authorization Server Metadata."""
    base = issuer.rstrip("/")
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/oauth/authorize",
        "token_endpoint": f"{base}/oauth/token",
        "registration_endpoint": f"{base}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "client_credentials"],
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": list(scopes_supported or DEFAULT_SCOPES),
    }


def parse_prm_tenant_path(
    request_path: str,
    ctx: ExternalContext,
    known_tenants: set[str],
) -> str | None:
    """Resolve a canonicalized PRM request path to its internal /tenants/<id> path."""
    norm_req = normalize_clean_path(request_path)
    if not norm_req.startswith(WELL_KNOWN_PRM_PREFIX):
        return None
    suffix = norm_req[len(WELL_KNOWN_PRM_PREFIX):]
    if ctx.prefix:
        if not suffix.startswith(ctx.prefix + "/"):
            return None
        suffix = suffix[len(ctx.prefix):]
    parts = [p for p in suffix.split("/") if p]
    if len(parts) == 2 and parts[0] == "tenants" and parts[1] in known_tenants:
        return f"/tenants/{parts[1]}"
    return None
PY

cat > "${PKG}/tokens.py" <<'PY'
"""Self-contained HMAC-SHA256 bearer token issuance and strict RFC 8707 verification."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import time
from typing import Any
from urllib.parse import urlsplit

from .proxy_origin import PathValidationError, normalize_scheme_and_host

_BAD_AUD_PATH_RE = re.compile(r"(?:%2f|%2e|\\)", re.IGNORECASE)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def issue_token(
    *,
    signing_secret: str,
    issuer: str,
    subject: str,
    audience: str | list[str],
    tenant_id: str,
    scope: str = "mcp:read mcp:write",
    ttl_seconds: int = 3600,
    now: int | None = None,
) -> str:
    """Issue an HS256 JWT-format bearer token."""
    ts = int(time.time()) if now is None else int(now)
    header = {"alg": "HS256", "typ": "JWT"}
    payload: dict[str, Any] = {
        "iss": issuer,
        "sub": subject,
        "aud": audience,
        "tenant_id": tenant_id,
        "scope": scope,
        "iat": ts,
        "exp": ts + ttl_seconds,
    }
    h_seg = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p_seg = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_seg}.{p_seg}.{_b64url_encode(sig)}"


def canonicalize_audience_uri(raw_aud: str) -> str | None:
    """Canonicalize an RFC 8707 audience URI (scheme+host case & default port only).

    Rejects query strings, fragments, trailing slashes, encoded slashes, and dot segments.
    """
    if not isinstance(raw_aud, str) or raw_aud != raw_aud.strip() or not raw_aud:
        return None
    parts = urlsplit(raw_aud)
    if parts.query or parts.fragment or not parts.scheme or not parts.netloc:
        return None
    try:
        scheme, host = normalize_scheme_and_host(parts.scheme, parts.netloc)
    except PathValidationError:
        return None
    path = parts.path
    if not path or path == "/" or path.endswith("/"):
        return None
    if _BAD_AUD_PATH_RE.search(path):
        return None
    if any(seg in (".", "..") for seg in path.split("/")):
        return None
    return f"{scheme}://{host}{path}"


@dataclass(frozen=True)
class TokenVerificationResult:
    ok: bool
    status_code: int
    error: str | None = None
    error_description: str | None = None
    claims: dict[str, Any] | None = None


def verify_bearer_token(
    *,
    token: str,
    signing_secret: str,
    expected_issuer: str,
    expected_resource: str,
    expected_tenant: str,
    required_scope: str | None = None,
    now: int | None = None,
) -> TokenVerificationResult:
    """Verify HS256 signature, issuer, expiry, tenant_id, and exact RFC 8707 audience."""
    parts = token.split(".")
    if len(parts) != 3:
        return TokenVerificationResult(False, 401, "invalid_token", "Malformed bearer token")

    h_seg, p_seg, s_seg = parts
    try:
        header = json.loads(_b64url_decode(h_seg).decode("utf-8"))
        payload = json.loads(_b64url_decode(p_seg).decode("utf-8"))
        sig = _b64url_decode(s_seg)
    except Exception:
        return TokenVerificationResult(False, 401, "invalid_token", "Token decoding failed")

    if not isinstance(header, dict) or header.get("alg") != "HS256":
        return TokenVerificationResult(False, 401, "invalid_token", "Unsupported token algorithm")

    signing_input = f"{h_seg}.{p_seg}".encode("ascii")
    expected_sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected_sig):
        return TokenVerificationResult(False, 401, "invalid_token", "Signature verification failed")

    ts = int(time.time()) if now is None else int(now)
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or int(exp) <= ts:
        return TokenVerificationResult(False, 401, "invalid_token", "Token has expired")

    if payload.get("iss") != expected_issuer:
        return TokenVerificationResult(False, 401, "invalid_token", "Token issuer mismatch")

    aud_raw = payload.get("aud")
    if isinstance(aud_raw, str):
        aud_list = [aud_raw]
    elif isinstance(aud_raw, list) and all(isinstance(x, str) for x in aud_raw):
        aud_list = aud_raw
    else:
        return TokenVerificationResult(False, 403, "invalid_token", "Missing audience claim")

    canonical_expected = canonicalize_audience_uri(expected_resource)
    if canonical_expected is None:
        return TokenVerificationResult(False, 403, "invalid_token", "Invalid expected resource")

    matched = False
    for raw_entry in aud_list:
        cand = canonicalize_audience_uri(raw_entry)
        if cand is not None and hmac.compare_digest(cand, canonical_expected):
            matched = True
            break
    if not matched:
        return TokenVerificationResult(False, 403, "invalid_token", "Audience mismatch")

    claim_tenant = payload.get("tenant_id")
    if claim_tenant is not None and claim_tenant != expected_tenant:
        return TokenVerificationResult(False, 403, "invalid_token", "Tenant claim mismatch")

    if required_scope:
        scopes = set(str(payload.get("scope", "")).split())
        if required_scope not in scopes:
            return TokenVerificationResult(False, 403, "insufficient_scope", f"Missing scope {required_scope}")

    return TokenVerificationResult(True, 200, claims=payload)
PY

cat > "${PKG}/metrics.py" <<'PY'
"""In-memory request metrics registry with X-Pilot-QA exclusion."""

from __future__ import annotations

import threading
from typing import Any, Mapping


def _is_pilot_qa(headers: Mapping[str, str]) -> bool:
    for k, v in headers.items():
        if k.lower() == "x-pilot-qa" and v.strip() == "1":
            return True
    return False


class MetricsRegistry:
    """Thread-safe request metrics for /api/metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._external_total = 0
        self._by_route: dict[str, int] = {}

    def record_request(self, route: str, headers: Mapping[str, str]) -> None:
        if _is_pilot_qa(headers):
            return
        with self._lock:
            self._external_total += 1
            self._by_route[route] = self._by_route.get(route, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "external_requests_total": self._external_total,
                "by_route": dict(self._by_route),
            }
PY

cat > "${PKG}/server.py" <<'PY'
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
        parts = [p for p in path.split("/") if p]
        if len(parts) == 2 and parts[0] == "tenants" and parts[1] in self.server.known_tenants:
            return parts[1], f"/tenants/{parts[1]}"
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
        try:
            ctx = resolve_external_context(
                headers=headers,
                default_host=self._default_host(),
                default_scheme="http",
                trusted_proxy_secret=self.server.config.trusted_proxy_secret,
            )
        except PathValidationError as exc:
            self._send_json(400, {"error": "invalid_request", "message": str(exc)})
            return

        if path == WELL_KNOWN_AS_PATH:
            self._send_json(200, build_as_metadata(self.server.config.issuer))
            return

        if path == WELL_KNOWN_PRM_PREFIX:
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
            ctx = resolve_external_context(
                headers=headers,
                default_host=self._default_host(),
                default_scheme="http",
                trusted_proxy_secret=self.server.config.trusted_proxy_secret,
            )
        except PathValidationError as exc:
            self._send_json(400, {"error": "invalid_request", "message": str(exc)})
            return

        self.server.metrics.record_request(path, headers)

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
PY

echo "Oracle fix applied to ${PKG}"

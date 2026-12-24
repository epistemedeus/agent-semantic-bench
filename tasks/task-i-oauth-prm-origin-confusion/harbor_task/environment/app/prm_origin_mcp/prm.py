"""RFC 9728 Protected Resource Metadata and RFC 8414 AS Metadata builders."""

from __future__ import annotations

from typing import Any

from .proxy_origin import ExternalContext

WELL_KNOWN_PRM_PREFIX = "/.well-known/oauth-protected-resource"
WELL_KNOWN_AS_PATH = "/.well-known/oauth-authorization-server"

DEFAULT_SCOPES = ["mcp:read", "mcp:write"]


def build_www_authenticate(
    ctx: ExternalContext,
    tenant_path: str,
    error: str | None = None,
    error_description: str | None = None,
) -> str:
    """Build the RFC 9728 Bearer WWW-Authenticate header."""
    # BUG: Uses tenant_path directly without prefix reconstruction or trailing-slash cleanup.
    metadata_url = f"{ctx.origin}{WELL_KNOWN_PRM_PREFIX}{tenant_path}"
    parts = [f'realm="mcp"', f'resource_metadata="{metadata_url}"']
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
    # BUG: Uses raw tenant_path without canonicalization or external prefix.
    resource_uri = f"{ctx.origin}{tenant_path}"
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
    """Resolve a PRM request path to its internal /tenants/<id> path, or None."""
    if not request_path.startswith(WELL_KNOWN_PRM_PREFIX):
        return None
    suffix = request_path[len(WELL_KNOWN_PRM_PREFIX):]
    # BUG: Only matches exact /tenants/<id>, ignoring ctx.prefix (e.g. /mcp)
    # and failing on trailing slashes.
    parts = [p for p in suffix.split("/") if p]
    if len(parts) == 2 and parts[0] == "tenants" and parts[1] in known_tenants:
        if suffix.endswith("/"):
            return f"/tenants/{parts[1]}/"
        return f"/tenants/{parts[1]}"
    return None

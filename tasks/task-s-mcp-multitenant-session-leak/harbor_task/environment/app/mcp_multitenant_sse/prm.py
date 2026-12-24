"""OAuth 2.1 Protected Resource Metadata (RFC 9728) helpers."""

from __future__ import annotations

from typing import Any

from .config import ServerConfig


def build_prm_metadata(config: ServerConfig, tenant_id: str | None = None) -> dict[str, Any]:
    """Build RFC 9728 Protected Resource Metadata document.

    NOTE: Starter implementation omits tenant scoping in the resource URI,
    appends a trailing slash, and omits scopes_supported.
    """
    origin = config.public_origin.rstrip("/")
    return {
        "resource": f"{origin}/mcp/",
        "authorization_servers": [config.issuer],
        "bearer_methods_supported": ["header"],
    }


def build_www_authenticate(
    config: ServerConfig,
    tenant_id: str,
    *,
    error: str | None = None,
    error_description: str | None = None,
    scope: str | None = None,
) -> str:
    """Build WWW-Authenticate header for 401 and 403 challenges.

    NOTE: Starter implementation omits RFC 9728 resource_metadata and scope hints.
    """
    return "Bearer"

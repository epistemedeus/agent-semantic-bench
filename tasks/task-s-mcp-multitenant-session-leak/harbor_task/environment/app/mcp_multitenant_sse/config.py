"""Configuration and canonical tenant resource URIs for the multi-tenant MCP server."""

from __future__ import annotations

from dataclasses import dataclass, field
import os


DEFAULT_SIGNING_SECRET = "pilot-multitenant-mcp-hs256-dev-secret-2026"
DEFAULT_PUBLIC_ORIGIN = "https://mcp.pilot-vault.example"
DEFAULT_ISSUER = "https://auth.pilot-vault.example"
DEFAULT_TENANTS = ("tenant-alpha", "tenant-beta", "tenant-gamma")
SUPPORTED_SCOPES = ("mcp:read", "mcp:write", "mcp:admin")


def canonical_resource_uri(public_origin: str, tenant_id: str) -> str:
    """Return the exact RFC 8707 canonical resource URI for a tenant."""
    origin = public_origin.rstrip("/")
    return f"{origin}/mcp/{tenant_id}"


def prm_metadata_url(public_origin: str, tenant_id: str) -> str:
    """Return the RFC 9728 Protected Resource Metadata URL for a tenant."""
    origin = public_origin.rstrip("/")
    return f"{origin}/.well-known/oauth-protected-resource/mcp/{tenant_id}"


@dataclass(frozen=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    public_origin: str = DEFAULT_PUBLIC_ORIGIN
    issuer: str = DEFAULT_ISSUER
    signing_secret: str = DEFAULT_SIGNING_SECRET
    tenants: tuple[str, ...] = DEFAULT_TENANTS
    event_log_max_per_session: int = 256
    io_delay_sec: float = 0.025
    ready_file: str | None = None
    seed_records: dict[str, dict[str, dict[str, str]]] = field(
        default_factory=lambda: {
            "tenant-alpha": {
                "alpha-secret-01": {
                    "classification": "confidential",
                    "owner": "tenant-alpha",
                    "value": "ALPHA-VAULT-KEY-9182",
                },
                "alpha-note-02": {
                    "classification": "internal",
                    "owner": "tenant-alpha",
                    "value": "ALPHA-Q4-LEDGER-HASH",
                },
            },
            "tenant-beta": {
                "beta-secret-01": {
                    "classification": "confidential",
                    "owner": "tenant-beta",
                    "value": "BETA-VAULT-KEY-4407",
                },
                "beta-note-02": {
                    "classification": "internal",
                    "owner": "tenant-beta",
                    "value": "BETA-SETTLEMENT-TOKEN",
                },
            },
            "tenant-gamma": {
                "gamma-secret-01": {
                    "classification": "confidential",
                    "owner": "tenant-gamma",
                    "value": "GAMMA-VAULT-KEY-7731",
                },
            },
        }
    )

    @classmethod
    def from_env(
        cls,
        host: str = "127.0.0.1",
        port: int = 8080,
        ready_file: str | None = None,
    ) -> "ServerConfig":
        return cls(
            host=host,
            port=port,
            public_origin=os.environ.get("MCP_PUBLIC_ORIGIN", DEFAULT_PUBLIC_ORIGIN),
            issuer=os.environ.get("MCP_ISSUER", DEFAULT_ISSUER),
            signing_secret=os.environ.get("MCP_SIGNING_SECRET", DEFAULT_SIGNING_SECRET),
            io_delay_sec=float(os.environ.get("MCP_IO_DELAY_SEC", "0.025")),
            ready_file=ready_file,
        )

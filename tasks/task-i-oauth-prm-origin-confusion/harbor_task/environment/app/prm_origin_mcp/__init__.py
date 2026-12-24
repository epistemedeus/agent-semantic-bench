"""Multi-tenant OAuth 2.0 PRM + RFC 8707 MCP HTTP server."""

from .server import ServerConfig, create_server

__all__ = ["ServerConfig", "create_server"]

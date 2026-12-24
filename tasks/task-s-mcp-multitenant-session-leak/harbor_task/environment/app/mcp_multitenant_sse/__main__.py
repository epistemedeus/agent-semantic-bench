"""CLI entry point for the multi-tenant Streamable HTTP MCP server."""

from __future__ import annotations

import argparse
import asyncio

from .config import ServerConfig
from .server import MultiTenantMCPServer


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Multi-tenant Streamable HTTP MCP server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--ready-file", default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    config = ServerConfig.from_env(host=args.host, port=args.port, ready_file=args.ready_file)
    server = MultiTenantMCPServer(config)
    try:
        asyncio.run(server.serve_forever())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

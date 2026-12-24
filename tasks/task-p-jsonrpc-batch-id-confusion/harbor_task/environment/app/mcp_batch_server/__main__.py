"""CLI entry point for mcp_batch_server."""

from __future__ import annotations

import argparse
import asyncio
import os

from .server import MCPBatchServer


def main() -> None:
    parser = argparse.ArgumentParser(description="Async Streamable HTTP MCP JSON-RPC 2.0 batch server")
    parser.add_argument("--host", default=os.environ.get("MCP_BATCH_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_BATCH_PORT", "8000")))
    args = parser.parse_args()

    server = MCPBatchServer(host=args.host, port=args.port)
    try:
        asyncio.run(server.serve_forever())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

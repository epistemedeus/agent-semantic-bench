"""CLI entry point for sse_mcp_server."""

from __future__ import annotations

import argparse
from .server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Streamable HTTP / SSE MCP server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host")
    parser.add_argument("--port", type=int, default=8080, help="Bind port")
    args = parser.parse_args()

    httpd = create_server(args.host, args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()

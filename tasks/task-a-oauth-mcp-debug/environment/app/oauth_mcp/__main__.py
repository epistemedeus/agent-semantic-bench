"""CLI entry point for running the OAuth 2.1 + MCP HTTP server."""

from __future__ import annotations

import argparse
import json
import sys

from .server import create_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the OAuth 2.1 PRM/DCR + MCP server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--issuer", default="https://auth.example.test")
    parser.add_argument("--resource-uri", default="https://api.example.test/mcp")
    parser.add_argument("--signing-key", default="dev-signing-key-change-me")
    args = parser.parse_args(argv)

    httpd = create_server(
        host=args.host,
        port=args.port,
        issuer=args.issuer,
        resource_uri=args.resource_uri,
        signing_key=args.signing_key.encode("utf-8"),
    )
    bound_host, bound_port = httpd.server_address[:2]
    print(json.dumps({"ready": True, "host": bound_host, "port": bound_port}), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""CLI entrypoint for oauth_pkce_mcp."""

from __future__ import annotations

import argparse
import os
import signal
import sys

from .server import ServerConfig, create_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the OAuth 2.1 PKCE authorization server and MCP resource servers.")
    parser.add_argument("--host", default=os.environ.get("PKCE_MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PKCE_MCP_PORT", "8080")))
    parser.add_argument("--issuer", default=os.environ.get("PKCE_MCP_ISSUER", "https://auth.example"))
    parser.add_argument("--signing-secret", default=os.environ.get("PKCE_MCP_SIGNING_SECRET", "dev-signing-secret-change-me"))
    parser.add_argument("--code-ttl", type=int, default=int(os.environ.get("PKCE_MCP_CODE_TTL", "300")))
    parser.add_argument("--token-ttl", type=int, default=int(os.environ.get("PKCE_MCP_TOKEN_TTL", "3600")))
    args = parser.parse_args(argv)

    server = create_server(ServerConfig(
        host=args.host,
        port=args.port,
        issuer=args.issuer,
        signing_secret=args.signing_secret,
        code_ttl=args.code_ttl,
        token_ttl=args.token_ttl,
    ))

    def _shutdown(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    bound_host, bound_port = server.server_address[:2]
    print(f"LISTENING http://{bound_host}:{bound_port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

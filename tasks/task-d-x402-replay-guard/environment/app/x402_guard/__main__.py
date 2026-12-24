"""CLI entry point for x402_guard HTTP 402 payment server."""

from __future__ import annotations

import argparse

from .server import ServerConfig, create_server


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run x402_guard HTTP 402 server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--payee",
        default="0x71C7656EC7ab88b098defB751B7401B5f6d8976F",
        help="EVM address authorized to receive USDC payments",
    )
    parser.add_argument("--facilitator-secret", default="dev-facilitator-secret")
    parser.add_argument("--quote-secret", default="dev-quote-secret")
    parser.add_argument("--admin-token", default="dev-admin-token")
    parser.add_argument("--quote-ttl-sec", type=int, default=300)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    cfg = ServerConfig(
        host=args.host,
        port=args.port,
        payee=args.payee,
        facilitator_secret=args.facilitator_secret,
        quote_secret=args.quote_secret,
        admin_token=args.admin_token,
        quote_ttl_sec=args.quote_ttl_sec,
    )
    server = create_server(cfg)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

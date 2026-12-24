"""CLI entry point for x402_bazaar."""

from __future__ import annotations

import argparse
from .server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="x402 v1/v2 Bazaar merchant and facilitator server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    srv = create_server(host=args.host, port=args.port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()

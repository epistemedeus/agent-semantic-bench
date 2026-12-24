"""CLI entry point for the x402 split-brain async gateway."""

from __future__ import annotations

import argparse
import asyncio

from .config import GatewayConfig
from .server import run_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the x402 split-brain async gateway")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db-path", default=None)
    args = parser.parse_args()
    cfg = GatewayConfig.from_env(host=args.host, port=args.port, db_path=args.db_path)
    asyncio.run(run_server(cfg))


if __name__ == "__main__":
    main()

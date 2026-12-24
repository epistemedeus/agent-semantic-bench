"""CLI entry point for mig_service."""

from __future__ import annotations

import argparse
import os

from .server import run_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Zero-downtime migration HTTP service")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default=os.environ.get("MIG_DB_PATH", "/tmp/mig_service.db"))
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, db_path=args.db)


if __name__ == "__main__":
    main()

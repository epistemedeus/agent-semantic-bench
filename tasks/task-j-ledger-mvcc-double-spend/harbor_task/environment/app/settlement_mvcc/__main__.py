"""CLI entry point for settlement_mvcc."""

from __future__ import annotations

import argparse
from pathlib import Path

from .server import SettlementHTTPServer


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-rail settlement service")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default="/tmp/settlement_mvcc.sqlite3")
    args = parser.parse_args()

    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    server = SettlementHTTPServer((args.host, args.port), args.db)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

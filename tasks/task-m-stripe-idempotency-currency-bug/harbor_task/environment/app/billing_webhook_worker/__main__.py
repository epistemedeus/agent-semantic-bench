"""CLI entrypoint for billing_webhook_worker."""

from __future__ import annotations

import argparse
import os

from .server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-currency billing webhook worker")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--db-path", default=os.environ.get("DB_PATH", "billing.db"))
    parser.add_argument(
        "--webhook-secret",
        default=os.environ.get("WEBHOOK_SECRET", "whsec_test_secret"),
    )
    args = parser.parse_args()
    srv = create_server(
        host=args.host,
        port=args.port,
        db_path=args.db_path,
        webhook_secret=args.webhook_secret,
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()

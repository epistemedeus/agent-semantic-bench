"""CLI entrypoint for the billing ledger server."""

from __future__ import annotations

import argparse
import os

from .server import BillingHTTPServer


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Billing webhook and ledger server")
    parser.add_argument("--host", default=os.environ.get("BILLING_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("BILLING_PORT", "8000")))
    parser.add_argument(
        "--secret",
        default=os.environ.get("BILLING_WEBHOOK_SECRET", "whsec_test_secret_2026"),
    )
    parser.add_argument(
        "--tolerance",
        type=int,
        default=int(os.environ.get("BILLING_TOLERANCE_SEC", "300")),
    )
    parser.add_argument(
        "--audit-delay",
        type=float,
        default=float(os.environ.get("BILLING_AUDIT_DELAY_SEC", "0.015")),
    )
    args = parser.parse_args(argv)

    server = BillingHTTPServer(
        (args.host, args.port),
        webhook_secret=args.secret,
        tolerance_seconds=args.tolerance,
        audit_delay_sec=args.audit_delay,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

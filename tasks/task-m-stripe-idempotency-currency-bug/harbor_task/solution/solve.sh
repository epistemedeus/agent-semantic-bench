#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG_DIR="${APP_DIR}/billing_webhook_worker"

if [ ! -d "${PKG_DIR}" ]; then
  echo "Package directory not found: ${PKG_DIR}" >&2
  exit 1
fi

cat <<'EOF' > "${PKG_DIR}/currencies.py"
"""Currency definitions, strict validation, and exact integer/Decimal formatting."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

BASE_USDC_CONTRACT = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
BASE_USDC_TREASURY_PAY_TO = "0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee"
BASE_USDC_NETWORK_V2 = "eip155:8453"
BASE_USDC_NETWORK_V1 = "base"
ALLOWED_USDC_NETWORKS = frozenset({BASE_USDC_NETWORK_V2, BASE_USDC_NETWORK_V1})
STRIPE_USD_FALLBACK_BUY_URL = "https://buy.stripe.com/7sY00keoqbLN899282eZ20F"
STRIPE_USD_FALLBACK_AMOUNT = "490.00"

CURRENCY_SPECS: dict[str, dict[str, Any]] = {
    "JPY": {"rail": "stripe", "decimals": 0, "scale": 1},
    "USD": {"rail": "stripe", "decimals": 2, "scale": 100},
    "USDC": {
        "rail": "base_usdc",
        "decimals": 6,
        "scale": 1_000_000,
        "network_v2": BASE_USDC_NETWORK_V2,
        "network_v1": BASE_USDC_NETWORK_V1,
        "contract": BASE_USDC_CONTRACT,
        "pay_to": BASE_USDC_TREASURY_PAY_TO,
    },
}

ALLOWED_EVENT_TYPES = frozenset({
    "payment.succeeded",
    "refund.succeeded",
    "charge.dispute.created",
})


class ValidationError(ValueError):
    """Deterministic payload validation error with HTTP status and machine code."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def validate_currency(currency: Any) -> str:
    if not isinstance(currency, str) or not currency.strip():
        raise ValidationError("UNSUPPORTED_CURRENCY", "Currency is required")
    code = currency.strip().upper()
    if code not in CURRENCY_SPECS:
        raise ValidationError("UNSUPPORTED_CURRENCY", f"Unsupported currency: {code}")
    return code


def validate_amount_minor(raw_amount: Any) -> int:
    # Reject booleans (bool is a subclass of int in Python), floats, strings, None, and <= 0.
    if isinstance(raw_amount, bool) or not isinstance(raw_amount, int):
        raise ValidationError("INVALID_AMOUNT", "amount_minor must be a positive integer")
    if raw_amount <= 0:
        raise ValidationError("INVALID_AMOUNT", "amount_minor must be strictly positive")
    return raw_amount


def format_minor_as_major(amount_minor: int, currency: str) -> str:
    spec = CURRENCY_SPECS[currency]
    decimals = int(spec["decimals"])
    if decimals == 0:
        return str(amount_minor)
    scale = Decimal(10) ** decimals
    value = Decimal(amount_minor) / scale
    quant = Decimal(1) / scale
    return f"{value.quantize(quant):f}"


def validate_usdc_routing(payload: dict[str, Any]) -> tuple[str, str, str]:
    pay_to = payload.get("pay_to")
    if not isinstance(pay_to, str) or pay_to.strip().lower() != BASE_USDC_TREASURY_PAY_TO.lower():
        raise ValidationError(
            "INVALID_PAY_TO",
            "USDC pay_to must match the authorized Base USDC treasury address",
        )
    token_contract = payload.get("token_contract")
    if (
        not isinstance(token_contract, str)
        or token_contract.strip().lower() != BASE_USDC_CONTRACT.lower()
    ):
        raise ValidationError(
            "INVALID_TOKEN_CONTRACT",
            "USDC token_contract must match the Base USDC contract address",
        )
    network = payload.get("network")
    if network is None:
        normalized_network = BASE_USDC_NETWORK_V2
    elif isinstance(network, str) and network.strip() in ALLOWED_USDC_NETWORKS:
        normalized_network = network.strip()
    else:
        raise ValidationError(
            "INVALID_NETWORK",
            "USDC network must be eip155:8453 or base",
        )
    return BASE_USDC_TREASURY_PAY_TO, BASE_USDC_CONTRACT, normalized_network


def validate_webhook_payload(payload: dict[str, Any]) -> dict[str, Any]:
    event_id = payload.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip():
        raise ValidationError("INVALID_PAYLOAD", "event_id must be a non-empty string")
    event_id = event_id.strip()

    account_id = payload.get("account_id")
    if not isinstance(account_id, str) or not account_id.strip():
        raise ValidationError("INVALID_PAYLOAD", "account_id must be a non-empty string")
    account_id = account_id.strip()

    event_type = payload.get("event_type")
    if not isinstance(event_type, str) or event_type.strip() not in ALLOWED_EVENT_TYPES:
        raise ValidationError("UNSUPPORTED_EVENT_TYPE", f"Unsupported event_type: {event_type}")
    event_type = event_type.strip()

    currency = validate_currency(payload.get("currency"))
    amount_minor = validate_amount_minor(payload.get("amount_minor"))

    pay_to = ""
    token_contract = ""
    network = ""
    if currency == "USDC":
        pay_to, token_contract, network = validate_usdc_routing(payload)

    raw_charge_id = payload.get("charge_id")
    if raw_charge_id is not None:
        if not isinstance(raw_charge_id, str) or not raw_charge_id.strip():
            raise ValidationError("INVALID_PAYLOAD", "charge_id must be a non-empty string")
        charge_id = raw_charge_id.strip()
    elif event_type == "payment.succeeded":
        charge_id = event_id
    else:
        raise ValidationError("INVALID_PAYLOAD", "charge_id is required for refunds and disputes")

    return {
        "event_id": event_id,
        "event_type": event_type,
        "account_id": account_id,
        "currency": currency,
        "amount_minor": amount_minor,
        "charge_id": charge_id,
        "pay_to": pay_to,
        "token_contract": token_contract,
        "network": network,
    }
EOF

cat <<'EOF' > "${PKG_DIR}/signature.py"
"""Constant-time HMAC-SHA256 webhook signature and replay-window verification."""

from __future__ import annotations

import hashlib
import hmac
import time


def compute_signature(secret: str, timestamp: int, raw_body: bytes) -> str:
    """Compute X-Webhook-Signature header value: t=<ts>,v1=<hex>."""
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_webhook_signature(
    secret: str,
    header_value: str | None,
    raw_body: bytes,
    now_ts: int | None = None,
    tolerance_sec: int = 300,
) -> tuple[bool, str | None]:
    """Verify X-Webhook-Signature header with replay window and constant-time digest check."""
    if not isinstance(header_value, str) or not header_value.strip():
        return False, "INVALID_SIGNATURE"

    parts: dict[str, str] = {}
    for item in header_value.split(","):
        if "=" not in item:
            return False, "INVALID_SIGNATURE"
        k, v = item.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k or not v or k in parts:
            return False, "INVALID_SIGNATURE"
        parts[k] = v

    ts_str = parts.get("t")
    sig = parts.get("v1")
    if not ts_str or not sig:
        return False, "INVALID_SIGNATURE"

    try:
        ts = int(ts_str)
    except ValueError:
        return False, "INVALID_SIGNATURE"

    current = int(time.time()) if now_ts is None else int(now_ts)
    if abs(current - ts) > tolerance_sec:
        return False, "SIGNATURE_TIMESTAMP_EXPIRED"

    signed_payload = f"{ts}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig.lower()):
        return False, "INVALID_SIGNATURE"

    return True, None
EOF

cat <<'EOF' > "${PKG_DIR}/db.py"
"""Atomic SQLite ledger storage with per-currency integer minor-unit isolation."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .currencies import CURRENCY_SPECS, format_minor_as_major


class BillingStore:
    """Transactional SQLite store enforcing per-currency isolation and atomic idempotency."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.db_path,
            timeout=10.0,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS balances (
                        account_id TEXT NOT NULL,
                        currency TEXT NOT NULL,
                        balance_minor INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (account_id, currency)
                    );
                    CREATE TABLE IF NOT EXISTS charges (
                        charge_id TEXT PRIMARY KEY,
                        account_id TEXT NOT NULL,
                        currency TEXT NOT NULL,
                        settled_minor INTEGER NOT NULL,
                        refunded_minor INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE TABLE IF NOT EXISTS idempotency_records (
                        idem_key TEXT PRIMARY KEY,
                        request_hash TEXT NOT NULL,
                        status_code INTEGER NOT NULL,
                        response_json TEXT NOT NULL,
                        created_at REAL NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS ledger_entries (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id TEXT NOT NULL,
                        account_id TEXT NOT NULL,
                        currency TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        delta_minor INTEGER NOT NULL,
                        charge_id TEXT NOT NULL,
                        created_at REAL NOT NULL
                    );
                    """
                )
            finally:
                conn.close()

    def apply_webhook_atomic(
        self,
        event: dict[str, Any],
        idem_keys: list[str],
        request_hash: str,
    ) -> tuple[int, dict[str, Any], str]:
        """Atomically check idempotency, validate charge bounds, and mutate per-currency balance."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                existing_rows: list[sqlite3.Row] = []
                for key in idem_keys:
                    row = conn.execute(
                        "SELECT idem_key, request_hash, status_code, response_json FROM idempotency_records WHERE idem_key = ?",
                        (key,),
                    ).fetchone()
                    if row is not None:
                        existing_rows.append(row)

                if existing_rows:
                    for row in existing_rows:
                        if row["request_hash"] != request_hash:
                            conn.execute("ROLLBACK")
                            return (
                                409,
                                {
                                    "error": "IDEMPOTENCY_CONFLICT",
                                    "message": "Idempotency key or event_id already used with different payload",
                                },
                                "rejected",
                            )
                    stored_resp = json.loads(existing_rows[0]["response_json"])
                    stored_resp["replayed"] = True
                    now = time.time()
                    for key in idem_keys:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO idempotency_records
                            (idem_key, request_hash, status_code, response_json, created_at)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                key,
                                request_hash,
                                int(existing_rows[0]["status_code"]),
                                existing_rows[0]["response_json"],
                                now,
                            ),
                        )
                    conn.execute("COMMIT")
                    return int(existing_rows[0]["status_code"]), stored_resp, "replayed"

                event_id = event["event_id"]
                event_type = event["event_type"]
                account_id = event["account_id"]
                currency = event["currency"]
                amount_minor = int(event["amount_minor"])
                charge_id = event["charge_id"]

                if event_type == "payment.succeeded":
                    existing_charge = conn.execute(
                        "SELECT charge_id FROM charges WHERE charge_id = ?",
                        (charge_id,),
                    ).fetchone()
                    if existing_charge is not None:
                        conn.execute("ROLLBACK")
                        return (
                            409,
                            {
                                "error": "IDEMPOTENCY_CONFLICT",
                                "message": f"Charge {charge_id} already settled",
                            },
                            "rejected",
                        )
                    delta_minor = amount_minor
                    conn.execute(
                        """
                        INSERT INTO charges (charge_id, account_id, currency, settled_minor, refunded_minor)
                        VALUES (?, ?, ?, ?, 0)
                        """,
                        (charge_id, account_id, currency, amount_minor),
                    )
                else:
                    charge_row = conn.execute(
                        "SELECT charge_id, account_id, currency, settled_minor, refunded_minor FROM charges WHERE charge_id = ?",
                        (charge_id,),
                    ).fetchone()
                    if charge_row is None:
                        conn.execute("ROLLBACK")
                        return (
                            404,
                            {
                                "error": "CHARGE_NOT_FOUND",
                                "message": f"Settled charge not found: {charge_id}",
                            },
                            "rejected",
                        )
                    if charge_row["currency"] != currency:
                        conn.execute("ROLLBACK")
                        return (
                            422,
                            {
                                "error": "CURRENCY_MISMATCH",
                                "message": f"Refund currency {currency} does not match settled currency {charge_row['currency']}",
                            },
                            "rejected",
                        )
                    if charge_row["account_id"] != account_id:
                        conn.execute("ROLLBACK")
                        return (
                            422,
                            {
                                "error": "ACCOUNT_MISMATCH",
                                "message": "Refund account_id does not match settled charge account_id",
                            },
                            "rejected",
                        )
                    settled_minor = int(charge_row["settled_minor"])
                    refunded_minor = int(charge_row["refunded_minor"])
                    if refunded_minor + amount_minor > settled_minor:
                        conn.execute("ROLLBACK")
                        return (
                            422,
                            {
                                "error": "REFUND_EXCEEDS_SETTLED",
                                "message": "Cumulative refunds and disputes cannot exceed settled amount",
                            },
                            "rejected",
                        )
                    delta_minor = -amount_minor
                    conn.execute(
                        "UPDATE charges SET refunded_minor = ? WHERE charge_id = ?",
                        (refunded_minor + amount_minor, charge_id),
                    )

                bal_row = conn.execute(
                    "SELECT balance_minor FROM balances WHERE account_id = ? AND currency = ?",
                    (account_id, currency),
                ).fetchone()
                current_minor = int(bal_row["balance_minor"]) if bal_row else 0
                new_minor = current_minor + delta_minor

                conn.execute(
                    """
                    INSERT INTO balances (account_id, currency, balance_minor)
                    VALUES (?, ?, ?)
                    ON CONFLICT(account_id, currency)
                    DO UPDATE SET balance_minor = excluded.balance_minor
                    """,
                    (account_id, currency, new_minor),
                )

                now = time.time()
                conn.execute(
                    """
                    INSERT INTO ledger_entries
                    (event_id, account_id, currency, event_type, delta_minor, charge_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (event_id, account_id, currency, event_type, delta_minor, charge_id, now),
                )

                resp = {
                    "status": "ok",
                    "replayed": False,
                    "event_id": event_id,
                    "event_type": event_type,
                    "account_id": account_id,
                    "charge_id": charge_id,
                    "currency": currency,
                    "decimals": CURRENCY_SPECS[currency]["decimals"],
                    "amount_minor": amount_minor,
                    "amount_major": format_minor_as_major(amount_minor, currency),
                    "balance_minor": new_minor,
                    "balance_major": format_minor_as_major(new_minor, currency),
                }
                resp_json = json.dumps(resp, sort_keys=True)
                for key in idem_keys:
                    conn.execute(
                        """
                        INSERT INTO idempotency_records
                        (idem_key, request_hash, status_code, response_json, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (key, request_hash, 200, resp_json, now),
                    )

                conn.execute("COMMIT")
                return 200, resp, "processed"
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            finally:
                conn.close()

    def get_account_balances(self, account_id: str) -> dict[str, Any]:
        """Return strictly isolated per-currency integer minor and exact major balances."""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT currency, balance_minor FROM balances WHERE account_id = ?",
                    (account_id,),
                ).fetchall()
                by_currency = {row["currency"]: int(row["balance_minor"]) for row in rows}
            finally:
                conn.close()

        balances: dict[str, Any] = {}
        for code, spec in CURRENCY_SPECS.items():
            minor = by_currency.get(code, 0)
            balances[code] = {
                "currency": code,
                "decimals": int(spec["decimals"]),
                "amount_minor": minor,
                "amount_major": format_minor_as_major(minor, code),
            }
        return {
            "account_id": account_id,
            "balances": balances,
        }
EOF

cat <<'EOF' > "${PKG_DIR}/metrics.py"
"""In-memory request and webhook counters excluding X-Pilot-QA: 1 traffic."""

from __future__ import annotations

import threading


class MetricsTracker:
    """Thread-safe metrics tracker that excludes X-Pilot-QA: 1 requests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.external_requests = 0
        self.webhooks_processed = 0
        self.webhooks_replayed = 0
        self.webhooks_rejected = 0

    def record_request(self, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            self.external_requests += 1

    def record_webhook(self, outcome: str, is_qa: bool = False) -> None:
        if is_qa:
            return
        with self._lock:
            if outcome == "processed":
                self.webhooks_processed += 1
            elif outcome == "replayed":
                self.webhooks_replayed += 1
            elif outcome == "rejected":
                self.webhooks_rejected += 1

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "external_requests": self.external_requests,
                "webhooks_processed": self.webhooks_processed,
                "webhooks_replayed": self.webhooks_replayed,
                "webhooks_rejected": self.webhooks_rejected,
            }
EOF

cat <<'EOF' > "${PKG_DIR}/processor.py"
"""Webhook event processor with strict validation and atomic idempotency."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .currencies import ValidationError, validate_webhook_payload
from .db import BillingStore


def compute_request_hash(event: dict[str, Any]) -> str:
    canonical = json.dumps(
        {
            "event_type": event["event_type"],
            "account_id": event["account_id"],
            "currency": event["currency"],
            "amount_minor": event["amount_minor"],
            "charge_id": event["charge_id"],
            "pay_to": event["pay_to"],
            "token_contract": event["token_contract"],
            "network": event["network"],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class WebhookProcessor:
    """Validated, idempotent, multi-currency webhook processor."""

    def __init__(self, store: BillingStore) -> None:
        self.store = store

    def process_event(
        self,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, Any], str]:
        try:
            event = validate_webhook_payload(payload)
        except ValidationError as exc:
            return (
                exc.status_code,
                {"error": exc.code, "message": exc.message},
                "rejected",
            )

        idem_keys = [f"event:{event['event_id']}"]
        if isinstance(idempotency_key, str) and idempotency_key.strip():
            idem_keys.append(f"idem:{idempotency_key.strip()}")

        request_hash = compute_request_hash(event)
        return self.store.apply_webhook_atomic(
            event=event,
            idem_keys=idem_keys,
            request_hash=request_hash,
        )
EOF

echo "Applied Task M oracle fix to ${PKG_DIR}"

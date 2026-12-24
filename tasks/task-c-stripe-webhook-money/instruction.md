# Billing Webhook and Multi-Currency Merchant Ledger Debugging

You are working inside `/app`, which contains a Python standard-library HTTP server (`billing_ledger`) that processes Stripe-style signed billing webhooks and maintains per-merchant multi-currency balances (`USD`, `JPY`, `USDC`).

The existing smoke test suite (`pytest tests/test_smoke.py`) passes out of the box, but production audits uncovered four coupled security and accounting defects. Fix all four defects in `billing_ledger/` while keeping the smoke tests passing.

## Required Behavior

### 1. Raw-Body HMAC-SHA256 Signature Verification (`billing_ledger/signatures.py`, `billing_ledger/server.py`)
- `POST /webhooks/billing` requires the `Billing-Signature` header in the format `t=<unix_seconds>,v1=<hex_hmac>[,v1=<hex_hmac>...]`.
- Parse comma-separated `key=value` segments (trimming surrounding whitespace).
  - There must be exactly one `t` parameter, and its value must be an unsigned base-10 integer string (digits only). Reject missing, malformed, or duplicate `t` parameters with HTTP `401`.
  - There must be at least one `v1` parameter. Each `v1` value must be a valid 64-character hexadecimal string. Reject missing or malformed `v1` values with HTTP `401`.
- Enforce the replay window: `abs(int(now) - timestamp) <= tolerance_seconds` (default `300`). Reject stale or far-future timestamps with HTTP `401`.
- Compute the expected HMAC-SHA256 digest over the exact raw HTTP request body bytes: `f"{timestamp}.".encode("ascii") + raw_body`. Never re-serialize parsed JSON before verifying the signature.
- Compare the expected digest against candidate `v1` signatures using `hmac.compare_digest`. Accept the request if at least one `v1` signature matches (to support secret rotation). Reject otherwise with HTTP `401`.

### 2. Atomic Webhook Idempotency Under Concurrency (`billing_ledger/idempotency.py`, `billing_ledger/ledger.py`, `billing_ledger/server.py`)
- Every webhook JSON payload must include a non-empty string `event_id`. It may also include an optional non-empty string `idempotency_key` (defaults to `event_id` if omitted).
- Two deliveries are duplicates if they share EITHER the same `event_id` OR the same `idempotency_key`.
- Idempotency check, ledger state mutation, and idempotency commit must be atomic across concurrent HTTP threads.
- When a duplicate arrives (sequentially or concurrently), the ledger mutation must execute at most once, and the duplicate request must return HTTP `200` with:
  `{"status": "duplicate", "event_id": "<req_event_id>", "idempotency_key": "<req_idem_key>", "original_event_id": "<first_event_id>"}`.
- Events that fail validation or business rules (HTTP `400`, `404`, `409`) must NOT permanently record their `event_id` or `idempotency_key`, and must leave balances unchanged.

### 3. Exact Multi-Currency Minor-Unit Arithmetic (`billing_ledger/currencies.py`, `billing_ledger/ledger.py`)
Supported currencies and their exact decimal scales and default dispute fees:
- `USD`: `2` decimal places (scale `100`), default dispute fee `1500` minor units (`$15.00`).
- `JPY`: `0` decimal places (scale `1`), default dispute fee `2000` minor units (`2000 JPY`).
- `USDC`: `6` decimal places (scale `1000000`), default dispute fee `15000000` minor units (`15.000000 USDC`).

Rules:
- Never use IEEE-754 `float` arithmetic for currency parsing, conversion, or formatting.
- Reject unsupported currencies with HTTP `400`.
- Event `data` must provide `amount_decimal` (a string matching `^\d+(?:\.\d+)?$`) and/or `amount_minor` (an exact JSON integer, not a `bool`, `float`, or string).
  - Both forms must represent a strictly positive amount (`> 0`).
  - For `amount_decimal`, the number of fractional digits after `.` must not exceed the currency's decimal places (`USD <= 2`, `JPY == 0` with no decimal point allowed, `USDC <= 6`). Reject excess precision (for example `"10.005"` USD, `"100.5"` JPY, `"100.0"` JPY, or `"1.0000001"` USDC) with HTTP `400`.
  - If both `amount_decimal` and `amount_minor` are provided, they must correspond to the exact same minor-unit integer; otherwise reject with HTTP `400`.
- Format `available_decimal` and `held_decimal` in `GET /accounts/<merchant_id>/balance` using exact integer/Decimal arithmetic with the currency's exact decimal places (for example `"19.99"` or `"-15.00"` for USD, `"500"` or `"-2000"` for JPY, `"12.345678"` or `"0.000000"` for USDC).

### 4. Refund-After-Partial-Dispute State Machine (`billing_ledger/ledger.py`)
For each charge:
`refundable_minor = captured_minor - refunded_minor - disputed_active_minor - disputed_lost_minor`.

Event transitions:
- `charge.succeeded`: requires `charge_id`, `merchant_id`, `currency`, and amount. Reject duplicate `charge_id` with HTTP `409`. Credits `available_minor += amount`.
- `refund.created`: requires `refund_id`, `charge_id`, and amount (currency, if provided, must match the charge's currency). Reject unknown `charge_id` with HTTP `404`, duplicate `refund_id` with HTTP `409`, and `amount > charge.refundable_minor` with HTTP `409`. On success: `available_minor -= amount`, `refunded_minor += amount`.
- `charge.dispute.created`: requires `dispute_id`, `charge_id`, amount, and optional `fee_minor` (exact integer `>= 0`, defaulting to the currency's default dispute fee). Reject unknown `charge_id` with HTTP `404`, duplicate `dispute_id` with HTTP `409`, and `amount > charge.refundable_minor` with HTTP `409`. On success:
  - `available_minor -= (amount + fee_minor)`
  - `held_minor += (amount + fee_minor)`
  - `charge.disputed_active_minor += amount`
  - Record dispute with `status = "open"`, `amount_minor = amount`, `fee_minor = fee_minor`.
- `charge.dispute.won`: requires `dispute_id`. Reject unknown `dispute_id` with HTTP `404`. Reject if `dispute.status != "open"` with HTTP `409`. On success:
  - `dispute.status = "won"`
  - `charge.disputed_active_minor -= dispute.amount_minor`
  - `held_minor -= (dispute.amount_minor + dispute.fee_minor)`
  - `available_minor += (dispute.amount_minor + dispute.fee_minor)`
- `charge.dispute.lost`: requires `dispute_id`. Reject unknown `dispute_id` with HTTP `404`. Reject if `dispute.status != "open"` with HTTP `409`. On success:
  - `dispute.status = "lost"`
  - `charge.disputed_active_minor -= dispute.amount_minor`
  - `charge.disputed_lost_minor += dispute.amount_minor`
  - `held_minor -= (dispute.amount_minor + dispute.fee_minor)`
  - Do NOT subtract from `available_minor` again (both `amount_minor` and `fee_minor` were already deducted from `available_minor` when the dispute was created).

## Verification
Run `pytest tests/test_smoke.py` inside `/app` for basic sanity checks. Final grading runs an isolated hidden black-box HTTP test suite against `python3 -m billing_ledger`.

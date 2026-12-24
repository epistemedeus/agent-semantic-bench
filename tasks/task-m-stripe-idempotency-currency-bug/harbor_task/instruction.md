# Task M: Multi-Currency Billing Webhook Worker Debugging

You are working in `/app` on `billing_webhook_worker/`, a Python stdlib + SQLite HTTP webhook worker that processes billing events across three rails and currencies:

- **JPY** (Stripe zero-decimal currency): minor unit is `1 JPY` (exponent `0`, scale `1`). Example: `amount_minor = 1500` is `"1500"` JPY, never `"15.00"`.
- **USD** (Stripe 2-decimal currency): minor unit is `1 cent` (exponent `2`, scale `100`). Example: `amount_minor = 49000` is `"490.00"` USD.
- **USDC** (Base USDC 6-decimal token): minor unit is `1e-6 USDC` (exponent `6`, scale `1000000`). Example: `amount_minor = 1500000` is `"1.500000"` USDC.
  - Required Base USDC contract: `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`
  - Required Base USDC treasury `pay_to`: `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`
  - Allowed Base USDC networks: `eip155:8453` (v2) or `base` (v1).

The existing sequential USD smoke tests in `tests/test_smoke.py` pass out of the box, but production audits revealed severe financial, concurrency, and security defects across `currencies.py`, `signature.py`, `db.py`, `processor.py`, `metrics.py`, and `server.py`.

## Required Fixes

### 1. Exact Per-Currency Integer Minor-Unit Math and Strict Currency Isolation
- Eliminate all `float` money arithmetic. Store and compute balances strictly in integer minor units (`int`) and format `amount_major` / `balance_major` using exact `Decimal` scaling per currency (`JPY: 0dp`, `USD: 2dp`, `USDC: 6dp`).
- Maintain strictly separate per-currency ledger balances per account in SQLite (`balances(account_id, currency, balance_minor)`). Crediting JPY, USD, and USDC to the same account must never blend across currencies.
- Validate all incoming webhook payloads strictly before mutating state:
  - Unknown or missing `currency` -> `422` with `{"error": "UNSUPPORTED_CURRENCY", ...}`.
  - Non-integer, boolean, float, string, missing, or non-positive (`<= 0`) `amount_minor` -> `422` with `{"error": "INVALID_AMOUNT", ...}`.
  - Unsupported `event_type` (allowed: `payment.succeeded`, `refund.succeeded`, `charge.dispute.created`) -> `422` with `{"error": "UNSUPPORTED_EVENT_TYPE", ...}`.
  - Missing or blank `event_id` or `account_id` -> `422` with `{"error": "INVALID_PAYLOAD", ...}`.
  - For `USDC` events:
    - `pay_to` must match `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee` (case-insensitive hex match); otherwise return `422` with `{"error": "INVALID_PAY_TO", ...}`.
    - `token_contract` must match `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` (case-insensitive hex match); otherwise return `422` with `{"error": "INVALID_TOKEN_CONTRACT", ...}`.
    - If `network` is provided, it must be `eip155:8453` or `base`; otherwise return `422` with `{"error": "INVALID_NETWORK", ...}`.

### 2. Atomic Webhook Idempotency, Conflict Detection, and Refund Bounds
- Serialize all state-mutating webhook writes atomically in SQLite (`BEGIN IMMEDIATE` transactions with a process lock and busy timeout) so concurrent deliveries of the same `event_id` or `Idempotency-Key` never double-credit or double-refund.
- Track both `event_id` and optional `Idempotency-Key` header with a canonical fingerprint of the semantic payload (`event_type`, `account_id`, `currency`, `amount_minor`, `charge_id`, normalized USDC routing fields):
  - Exact duplicate delivery -> return `200` with `"replayed": true` and the original deterministic result, without mutating balances.
  - Same `event_id` or `Idempotency-Key` with a different amount, currency, account, event type, or charge -> return `409 Conflict` with `{"error": "IDEMPOTENCY_CONFLICT", ...}`, without mutating balances.
  - Rejected requests (`400`, `401`, `404`, `422`) must not claim idempotency keys or mutate balances.
- Track settled charges in SQLite by `charge_id` (defaulting to `event_id` on `payment.succeeded` if `charge_id` is omitted):
  - For `refund.succeeded` and `charge.dispute.created`:
    - Require a valid `charge_id` referencing an existing settled charge; unknown charge -> `404` with `{"error": "CHARGE_NOT_FOUND", ...}`.
    - Currency must match the settled charge currency; mismatch -> `422` with `{"error": "CURRENCY_MISMATCH", ...}`.
    - Account must match the settled charge account; mismatch -> `422` with `{"error": "ACCOUNT_MISMATCH", ...}`.
    - Cumulative refunded/disputed minor units must never exceed the settled minor units; over-refund -> `422` with `{"error": "REFUND_EXCEEDS_SETTLED", ...}`.

### 3. Webhook Signature Verification and Replay Window
- Enforce `X-Webhook-Signature: t=<unix_timestamp>,v1=<hex_hmac_sha256>` on `POST /webhooks/billing`:
  - Missing or malformed header -> `401` with `{"error": "INVALID_SIGNATURE"}`.
  - Timestamp outside `300` seconds of current time (past or future) -> `401` with `{"error": "SIGNATURE_TIMESTAMP_EXPIRED"}`.
  - Constant-time HMAC-SHA256 verification using `hmac.compare_digest` over `f"{timestamp}.{raw_body}"`; mismatch -> `401` with `{"error": "INVALID_SIGNATURE"}`.

### 4. Health, Metrics Isolation, and Payment Metadata
- `GET /healthz` must continue returning `200 {"status": "ok"}`.
- `GET /api/metrics` must exclude requests carrying `X-Pilot-QA: 1` from `external_requests` and webhook counters.
- Preserve `GET /api/billing/info` and `GET /api/paid-report` (HTTP `402` with x402 v2 `PAYMENT-REQUIRED` header containing `extensions.bazaar`, x402 v1 `outputSchema.input`, Base USDC treasury `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`, contract `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`, and separate Stripe USD card fallback `https://buy.stripe.com/7sY00keoqbLN899282eZ20F`).

## Verification
Run the smoke suite with `pytest -v tests/test_smoke.py` and verify all edge cases across JPY, USD, USDC, concurrency, idempotency conflicts, refund bounds, signature verification, and QA metrics filtering.

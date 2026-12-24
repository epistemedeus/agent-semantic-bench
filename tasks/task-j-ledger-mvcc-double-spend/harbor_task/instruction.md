# Multi-Rail Settlement Service MVCC & Asset Isolation Debugging

You are debugging a Python standard-library HTTP + SQLite multi-rail payment settlement service located in `/app/settlement_mvcc/`.

The service manages three strictly segregated settlement rails:
- **USD** (Stripe rail): 2 decimal places (integer cents), Stripe USD card fallback `buy_url`: `https://buy.stripe.com/7sY00keoqbLN899282eZ20F`.
- **USDC** (Base rail): 6 decimal places (atomic micro-units), network `eip155:8453` (legacy `base`), contract `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`, treasury `payTo`: `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`.
- **OUSD** (Tempo rail): 6 decimal places (atomic micro-units), network `tempo`.

Sequential smoke tests (`pytest tests/test_smoke.py`) pass out of the box, but the service fails under concurrency, multi-rail precision, batch failure, and telemetry invariants.

## Required Fixes

### 1. Atomic Serialization, MVCC Double-Spend Prevention & Idempotency
- Serialize all balance mutations and idempotency checks inside an atomic SQLite `BEGIN IMMEDIATE` transaction (with WAL mode and busy timeout) and enforce optimistic MVCC `version` checks on `(account_id, asset)` rows so concurrent debits can never drive any balance negative or double-spend funds.
- Concurrent requests to `POST /v1/deposits`, `POST /v1/settlements`, `POST /v1/payouts`, or `POST /v1/settlements/batch` sharing the same `Idempotency-Key` (header `Idempotency-Key` or JSON `idempotency_key`) with the same canonical payload must execute at most once and return the stored response (with `"replayed": true` on replays).
- Reusing an existing `Idempotency-Key` with a different operation or payload (amount, asset, accounts, destination, or batch items) must return HTTP `409` with `{"error": {"code": "IDEMPOTENCY_CONFLICT", "message": "..."}}` and mutate no balances.
- Failed requests must roll back cleanly and must not persist partial state.

### 2. Strict Asset Isolation, Exact Minor-Unit Arithmetic & Treasury Validation
- Store balances strictly per `(account_id, asset)` in integer minor units with an MVCC `version` column. Never share a single balance across `USD`, `USDC`, and `OUSD`, and never blend or sum totals across currencies.
- Parse monetary amounts with exact `Decimal` arithmetic (never `float`). Accept positive decimal strings matching `^[0-9]+(\.[0-9]+)?$` (or positive integers) with at most the asset's decimal precision (`USD`: 2dp, `USDC`: 6dp, `OUSD`: 6dp).
  - Return HTTP `422` with `INVALID_PRECISION` when fractional digits exceed the asset's decimal scale.
  - Return HTTP `422` with `INVALID_AMOUNT` for floats, booleans, non-numeric strings, scientific notation, zero, or negative amounts.
  - Return HTTP `422` with `UNKNOWN_ASSET` for unsupported asset codes.
- On `POST /v1/settlements` and batch items, if `destination_asset` is supplied and differs from `asset`, return HTTP `422` with `ASSET_MISMATCH`.
- On Base `USDC` payouts (`POST /v1/payouts`) and any `USDC` settlement specifying `pay_to` or targeting `destination_account_id == "treasury"`, require `pay_to` to equal `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`. Reject missing or non-matching addresses with HTTP `422` and `INVALID_PAYTO`.
- Keep the Stripe USD `buy_url` (`https://buy.stripe.com/7sY00keoqbLN899282eZ20F`) strictly separate from `USDC` and `OUSD` rail metadata and balances.

### 3. Atomic Batch Settlements & Deterministic Non-2xx Error Codes
- `POST /v1/settlements/batch` must execute all items inside a single atomic transaction.
- If any item fails validation, precision, asset matching, treasury `pay_to` validation, or insufficient funds, roll back the entire batch with zero balance changes and return a deterministic non-2xx status:
  - `409` with `INSUFFICIENT_FUNDS`
  - `409` with `IDEMPOTENCY_CONFLICT`
  - `422` with `INVALID_PRECISION`, `INVALID_AMOUNT`, `ASSET_MISMATCH`, `INVALID_PAYTO`, or `UNKNOWN_ASSET`
- Error responses must use the structured JSON envelope:
  `{"error": {"code": "<CODE>", "message": "<details>", "item_index": <int_for_batch>}}`.

### 4. Metrics QA Header Exclusion
- `GET /api/metrics` must expose external request and mutation counters (`external_requests`, `settlements_committed`, `payouts_committed`, `batches_committed`, `errors_returned`).
- Any request carrying header `X-Pilot-QA: 1` (case-insensitive header name) must be excluded from all `/api/metrics` external counters.

## Verification
- Keep `pytest tests/test_smoke.py` passing.
- Ensure the server starts cleanly via `python3 -m settlement_mvcc --host 127.0.0.1 --port <port> --db <path>` using only the Python standard library.

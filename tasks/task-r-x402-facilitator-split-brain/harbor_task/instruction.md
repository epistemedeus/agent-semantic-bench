# Task R: Fix 5 Coupled Split-Brain Defects in the Async x402 Payment Gateway

## Context
You are debugging a 12-module Python stdlib async (`asyncio` + `sqlite3`) x402 multi-rail payment gateway, facilitator client, and ledger located in `/app/x402_splitbrain/`:

- `x402_splitbrain/__init__.py`
- `x402_splitbrain/__main__.py`
- `x402_splitbrain/config.py`
- `x402_splitbrain/assets.py`
- `x402_splitbrain/bazaar.py`
- `x402_splitbrain/crypto.py`
- `x402_splitbrain/nonces.py`
- `x402_splitbrain/facilitator.py`
- `x402_splitbrain/ledger.py`
- `x402_splitbrain/retry_coord.py`
- `x402_splitbrain/metrics.py`
- `x402_splitbrain/server.py`

The unit smoke suite (`pytest tests/test_smoke.py`) passes out of the box, but production traffic exhibits five coupled cross-layer failures across concurrency, timeout recovery, cross-chain replay protection, atomic-unit ledger accounting, and x402 v2 Bazaar metadata preservation.

## Required Fixes

### 1. Concurrent Retry Split-Brain (`retry_coord.py`, `ledger.py`, `nonces.py`, `server.py`)
- Replace the racy in-memory cache check with atomic SQLite `BEGIN IMMEDIATE` intent reservation and a strict state machine (`RESERVED -> SETTLING -> SETTLED | PENDING_RECONCILIATION | FAILED`, with `PENDING_RECONCILIATION -> SETTLED | FAILED`).
- Coordinate concurrent identical retries with single-flight async synchronization so that N concurrent requests sharing an `Idempotency-Key` trigger at most 1 facilitator settlement attempt and at most 1 ledger credit, returning the exact original receipt (with `PAYMENT-RESPONSE` and `X-Idempotent-Replay: true` on replays).
- Enforce `request_fingerprint` matching on `Idempotency-Key` reuse: reusing an existing `Idempotency-Key` with a different amount, asset, chain, payer, payTo, or resource payload MUST return HTTP `409` with `{"error": "IDEMPOTENCY_CONFLICT", ...}`.
- Enforce the same idempotency and conflict rules on `POST /api/v1/stripe/credit`.

### 2. Partial Settlement Timeout Split-Brain (`retry_coord.py`, `ledger.py`, `nonces.py`)
- When `AsyncFacilitator.settle` raises `FacilitatorTimeoutError` (`TIMEOUT_AMBIGUOUS`), NEVER credit the ledger and NEVER return HTTP `200`.
- Transition the intent and nonce to `PENDING_RECONCILIATION` (keeping the nonce locked so a retry with a new idempotency key cannot double-spend it) and return HTTP `504` with `{"error": "SETTLEMENT_PENDING_RECONCILIATION", "idempotency_key": ..., "tx_ref": ...}`.
- Implement deterministic reconciliation in both `RetryCoordinator.reconcile_pending()` (`POST /api/v1/reconcile`) and on retry of the same `Idempotency-Key`:
  - If `facilitator.query_status(tx_ref)` reports `COMMITTED`, atomically transition `PENDING_RECONCILIATION -> SETTLED`, credit the ledger exactly once, mark the nonce `SETTLED`, and return the HTTP `200` receipt with `PAYMENT-RESPONSE`.
  - If it reports `FAILED`, transition `PENDING_RECONCILIATION -> FAILED` without crediting the ledger and return HTTP `402` (preserving full Bazaar metadata).
  - If it reports `PENDING` (or unknown), keep `PENDING_RECONCILIATION` and return HTTP `504` `SETTLEMENT_PENDING_RECONCILIATION`.

### 3. Cross-Chain Nonce Replay & Domain-Separated Signatures (`assets.py`, `crypto.py`, `nonces.py`)
- Canonicalize chain aliases strictly: `base` / `base-mainnet` / `eip155:8453` -> `eip155:8453`; `solana` / `solana-mainnet` / `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp` -> `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`.
- Canonicalize EVM hex addresses (strict `0x` + 40 hex chars, lowercased) and validate Solana base58 addresses (case-sensitive).
- Persist nonces in SQLite keyed by `PRIMARY KEY (canonical_chain, canonical_payer, nonce)`. Reject any cross-alias, case-variation, or cross-key replay with HTTP `409` `{"error": "NONCE_REPLAYED", ...}`.
- Bind HMAC-SHA256 authorization signatures strictly to:
  `x402-auth-v2|<canonical_chain>|<asset_contract>|<canonical_pay_to>|<canonical_payer>|<amount_atomic>|<nonce>|<valid_before>`
- Use constant-time `hmac.compare_digest`, reject missing/empty signatures on both v1 and v2 with HTTP `402` `INVALID_SIGNATURE`, and reject expired authorizations (`validBefore <= now`) with HTTP `402` `AUTHORIZATION_EXPIRED`.

### 4. Exact Atomic-Unit Arithmetic & Strict Multi-Rail Ledger Isolation (`assets.py`, `ledger.py`)
- Eliminate all `float` money arithmetic. Use exact `int` and `decimal.Decimal` parsing/formatting. Reject sub-atomic precision (e.g., `0.0000005` USDC or `12.345` USD), negative/zero values, booleans, and malformed strings with HTTP `422` `INVALID_AMOUNT`.
- Enforce exact Base USDC treasury `payTo` (`0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`) and contract (`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`), and Solana USDC treasury `payTo` (`8xG4kP2mN7qR9vT3wY5zB1cD6fH8jL4nQ2sU7vW9xY3z`) and mint (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`). Reject any other `payTo` with HTTP `422` `INVALID_PAYTO` and any other asset contract with HTTP `422` `INVALID_ASSET`.
- Maintain strictly isolated integer atomic balances per rail in `GET /api/v1/ledger/balances`: `eip155:8453:USDC` (6 decimals), `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp:USDC` (6 decimals), and `stripe:USD` (2 decimals). Never blend balances across rails.

### 5. x402 v2 Bazaar Retry Preservation & Metrics Isolation (`bazaar.py`, `metrics.py`)
- Every paid HTTP `402` response (initial AND every retry after invalid, expired, insufficient, or rejected payment) MUST emit:
  1. x402 v2 `PAYMENT-REQUIRED` base64 JSON header with `extensions.bazaar` (`info.input`, `info.output`, `schema`).
  2. x402 v1 `accepts[*].outputSchema.input` and `outputSchema.output`.
  3. Strictly separate Stripe USD `card_fallback` (`https://buy.stripe.com/7sY00keoqbLN899282eZ20F`, `currency: "USD"`, `amount_cents: 49000`, `amount_usd: "490.00"`).
- Keep `GET /healthz` returning HTTP `200`.
- Exclude any request carrying `X-Pilot-QA: 1` from `GET /api/metrics` external counters.

## Verification
Run `pytest tests/test_smoke.py` from `/app` to confirm baseline smoke behavior, and ensure all five cross-layer invariants hold under concurrent load, timeout injection, and restart-safe SQLite persistence.

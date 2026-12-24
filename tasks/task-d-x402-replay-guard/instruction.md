# Task: Fix HTTP 402 Payment Verification and Replay Guard Defects (`x402_guard`)

You are debugging a multi-file Python HTTP `402 Payment Required` USDC micropayment gateway located in `/app/x402_guard/`.

The existing smoke tests (`pytest tests/test_smoke.py`) pass, but security review uncovered five coupled payment-verification and replay-protection defects across `resources.py`, `units.py`, `pricing.py`, `receipts.py`, and `server.py`.

## Architecture Overview

- `x402_guard/resources.py`: Request path canonicalization and validation.
- `x402_guard/units.py`: Atomic USDC unit parsing (USDC has 6 decimal places; 1 USDC = `1000000` atomic units).
- `x402_guard/pricing.py`: Thread-safe endpoint price table, `price_version` tracking, and HMAC-signed 402 quote issuance/verification.
- `x402_guard/receipts.py`: Facilitator receipt HMAC verification, payee validation, quote binding, and single-use `tx_hash` replay protection.
- `x402_guard/server.py`: Threaded stdlib HTTP server exposing:
  - `GET /health`
  - Paid endpoints: `GET /api/v1/quote-feed` (initial `50000`), `GET /api/v1/report` (initial `250000`), `GET /api/v1/batch-score` (initial `1000000`)
  - Admin endpoint: `POST /admin/price` (requires `Authorization: Bearer <admin_token>`)

## Required Security Fixes

### 1. Stale Quote Rejection After Price Updates
- Quotes are HMAC-signed with `quote_id`, canonical `resource`, `price_atomic`, `price_version`, `payee`, and `expires_at`.
- When `POST /admin/price` updates an endpoint's price, it increments that endpoint's `price_version`.
- During payment verification, you MUST verify not only that the quote signature is valid and unexpired, but also that:
  - the quote was issued for the canonical requested `resource` and the server's `payee`,
  - `quote.price_version` matches the endpoint's current `price_version`,
  - `quote.price_atomic >= current_price_atomic`, and
  - `receipt.amount_atomic >= current_price_atomic` (and `>= quote.price_atomic`).
- Stale or superseded quotes (including quotes issued before a price increase, even if unexpired or paired with a higher receipt amount) MUST be rejected with HTTP `402`.

### 2. Global Single-Use Receipt Replay Protection & Endpoint Binding
- A facilitator-signed receipt's `tx_hash` MUST be globally single-use across the entire server, normalized case-insensitively (e.g., `0xABCD...` and `0xabcd...` are the same transaction).
- `receipt.resource` and `quote.resource` MUST match the canonical requested endpoint; a receipt minted for `/api/v1/quote-feed` MUST NOT unlock `/api/v1/report`.
- Receipt consumption MUST be atomic under a lock so concurrent requests presenting the same `tx_hash` allow at most one `200 OK` response and reject all others (`409 Conflict` or `402`).
- Only consume a `tx_hash` after all signature, payee, quote, resource, and amount checks pass so malformed/rejected probes cannot poison unrelated state.

### 3. Strict Resource Path Canonicalization
- Normalize request targets consistently across routing, pricing, quote issuance, and receipt verification:
  - Strip query string (`?`) and fragment (`#`).
  - Reject percent-encoded slashes (`%2f`/`%2F`), backslashes (`\` or `%5c`/`%5C`), null bytes (`%00`), repeated slashes (`//`), and dot-segments (`.`, `..`, `%2e`, `%2E`) with HTTP `400`.
  - Strip a single trailing slash on non-root paths (e.g., `/api/v1/report/` -> `/api/v1/report`).
- Unknown routes MUST return HTTP `404`; NEVER fall back to a cheaper default price.
- `receipt.resource` and `quote.resource` MUST match the canonical path exactly (reject non-canonical paths such as trailing-slash or encoded variants inside signed payloads).

### 4. Payee Address Verification
- Validate that `payee` is a valid 42-character EVM address (`^0x[0-9a-fA-F]{40}$`).
- Require `receipt.payee` AND `quote.payee` to match the server's configured `--payee` address case-insensitively (so valid EIP-55 checksummed and lowercase variants of the server's payee pass, while any other address is rejected with HTTP `402` or `403` even when validly signed by the facilitator).

### 5. Strict Canonical Atomic USDC Unit Parsing
- Atomic USDC amounts in both `POST /admin/price` (`price_atomic`) and payment receipts (`receipt.amount_atomic`, `quote.price_atomic`) MUST be parsed with exact integer semantics and NO float conversion:
  - Accept strict JSON integers (`type(x) is int`, NOT `bool`) in the inclusive uint64 range `1 <= x <= 2**64 - 1`.
  - Accept canonical base-10 digit strings matching `^[1-9][0-9]*$` whose integer value is in `1 <= int(x) <= 2**64 - 1`.
  - Reject floats (`50000.0`, `50000.9`), booleans (`true`/`false`), zero or negative numbers (`0`, `-50000`), leading-zero strings (`"050000"`), decimal/scientific/signed/whitespace strings (`"50000.0"`, `"5e4"`, `"+50000"`, `" 50000 "`), and values exceeding `2**64 - 1` with HTTP `400` or `402`.
  - Preserve exact integer precision above `2**53` (e.g., `9007199254740993` must NOT be rounded to `9007199254740992`).

## Constraints
- Use only the Python standard library inside `x402_guard/`.
- Keep all CLI flags (`--host`, `--port`, `--payee`, `--facilitator-secret`, `--quote-secret`, `--admin-token`), JSON response shapes, and HMAC signing formats backward-compatible with `tests/test_smoke.py`.
- Run `pytest tests/test_smoke.py` to confirm baseline functionality remains intact.

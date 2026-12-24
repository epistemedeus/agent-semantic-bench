# Task K: x402 v1/v2 Bazaar Negotiation and EIP-712 Facilitator Debugging

You are working in `/app`, a Python stdlib x402 v1/v2 merchant and facilitator HTTP server (`x402_bazaar`).
The starter smoke tests (`pytest tests/test_smoke.py`) pass out of the box, yet production payment negotiation and verification have four coupled security and interoperability defects.

## Architecture
- `x402_bazaar/eip712.py`: Base USDC EIP-712 `TransferWithAuthorization` domain separator, struct hashing, and deterministic 65-byte signature verification.
- `x402_bazaar/bazaar.py`: x402 v2 `PAYMENT-REQUIRED` base64 header builder (with `extensions.bazaar`), x402 v1 `outputSchema.input` body builder, and separate Stripe USD `card_fallback` metadata.
- `x402_bazaar/facilitator.py`: Payment header parser, EIP-712 verification, and settlement nonce registry (`/facilitator/verify`, `/facilitator/settle`).
- `x402_bazaar/middleware.py`: Paid route enforcement for `POST /api/v2/audit` and `GET /api/v2/report`, protocol version negotiation (`PAYMENT-SIGNATURE` vs `X-PAYMENT`), and `PAYMENT-RESPONSE` receipt encoding.
- `x402_bazaar/metrics.py`: External request counter tracking served at `GET /api/metrics`.
- `x402_bazaar/server.py`: Threaded HTTP server wiring paid routes, facilitator endpoints, `/health`, and `/api/metrics`.

## Canonical Constants
- Treasury `payTo`: `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`
- Base USDC asset contract: `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`
- Network identifier: `eip155:8453` for x402 v2, `base` for x402 v1
- EIP-712 domain: `name="USD Coin"`, `version="2"`, `chainId=8453`, `verifyingContract="0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"`
- Route atomic USDC prices (6 decimals):
  - `POST /api/v2/audit`: `500000` (0.50 USDC)
  - `GET /api/v2/report`: `250000` (0.25 USDC)
- Stripe USD card fallback (kept strictly separate from USDC atomic amounts under `card_fallback`):
  - `currency`: `"USD"`
  - `amount_usd`: `"490.00"`
  - `buy_url`: `"https://buy.stripe.com/7sY00keoqbLN899282eZ20F"`
  - `offers_url`: `"https://samedaydesk.com/#offers"`

## Required Fixes
1. **Preserve full x402 v2 + v1 + Bazaar + Stripe fallback metadata on EVERY 402 response (initial and retries)**:
   - Both initial unpaid requests AND failed-payment retries (invalid base64, malformed signature, wrong domain, underpayment, expired window, wrong `payTo`, replayed nonce, or network/header mismatch) on `POST /api/v2/audit` and `GET /api/v2/report` MUST return HTTP 402 containing:
     - Header `PAYMENT-REQUIRED`: standard base64-encoded UTF-8 JSON with `x402Version: 2`, `resource`, `accepts` (using `network: "eip155:8453"`, `asset`, `amount`, `payTo`), and `extensions.bazaar` containing `info.input`, `info.output`, and `schema`.
     - JSON body with x402 v1 compatibility: `x402Version: 1`, `accepts` (using `network: "base"`, `asset`, `maxAmountRequired`, `payTo`, and `outputSchema.input` + `outputSchema.output`), AND a separate `card_fallback` object carrying the Stripe USD `buy_url` and `currency: "USD"` without mixing USD into USDC atomic fields.
2. **Fail-closed EIP-712 and payment payload verification**:
   - Never fall through to `isValid: true` or HTTP 200 on decode errors, missing fields, malformed signatures, wrong `v` (must be 27 or 28), non-hex or wrong-length signatures (must be exact 65 bytes / `0x` + 130 hex chars), wrong EIP-712 domain (`name`, `version`, `chainId`, `verifyingContract`), wrong `to` (must match treasury `payTo` case-insensitively), invalid or insufficient `value` (must be strict base-10 integer atomic units >= required amount, rejecting floats, booleans, negative values, or leading-zero strings like `"0500000"`), or invalid time windows (`validAfter <= now < validBefore`).
   - Both `/facilitator/verify` and `/facilitator/settle` must enforce the exact same strict validation and return HTTP 402 (or `isValid: false` on verify) on any failure.
3. **Protocol negotiation, unified cross-version nonce replay protection, and `PAYMENT-RESPONSE` receipt**:
   - Enforce header-to-network matching: `PAYMENT-SIGNATURE` requires x402 v2 (`x402Version == 2`, `network == "eip155:8453"`), and `X-PAYMENT` requires x402 v1 (`x402Version == 1`, `network == "base"`).
   - Share a single thread-safe nonce store across v1, v2, and `/facilitator/settle` keyed by canonical `(payer_lower, nonce_lower)` so a consumed authorization cannot be replayed by switching between `PAYMENT-SIGNATURE` and `X-PAYMENT`, across endpoints, or concurrently.
   - Return a base64-encoded JSON `PAYMENT-RESPONSE` header on every valid paid HTTP 200 response containing `success: true`, `payer`, `payTo`, `network`, `asset`, `amount`, `nonce`, and `transaction`.
4. **Exclude `X-Pilot-QA: 1` requests from `/api/metrics` external counters**:
   - Requests carrying header `X-Pilot-QA: 1` (case-insensitive header name, trimmed value `"1"`) MUST NOT increment external request, 402 challenge, or 200 settlement counters reported by `GET /api/metrics`.

## Verification
Run the smoke suite before and after your changes:
```bash
pytest -v tests/test_smoke.py
```
Keep the implementation pure Python stdlib with no third-party runtime dependencies.

# Task K: x402 v1/v2 Bazaar Negotiation and EIP-712 Facilitator Debugging

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` coding/security debugging task targeting HUD DataVendor Rank #1.

## Overview
`x402_bazaar` is a pure Python stdlib x402 v1/v2 merchant and facilitator HTTP server serving paid routes (`POST /api/v2/audit`, `GET /api/v2/report`), facilitator endpoints (`/facilitator/verify`, `/facilitator/settle`), `/health`, and `/api/metrics`.

Canonical settlement constants:
- Base USDC treasury `payTo`: `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`
- Base USDC asset contract: `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`
- Network identifiers: `eip155:8453` (x402 v2) and `base` (x402 v1)
- Stripe USD card fallback: `https://buy.stripe.com/7sY00keoqbLN899282eZ20F` ($490.00 USD Fix Pack, strictly separated under `card_fallback`) and `https://samedaydesk.com/#offers`

## Defects Covered
1. **Retry 402 metadata stripping**: Initial and retry HTTP 402 responses must preserve the base64 x402 v2 `PAYMENT-REQUIRED` header with `extensions.bazaar` (`info.input`, `info.output`, `schema`), x402 v1 `outputSchema.input`, and the separate Stripe USD `card_fallback`.
2. **Fail-open EIP-712 signature verification**: Malformed base64/JSON, invalid 65-byte signatures, bad `v` bytes, tampered fields, wrong EIP-712 domain (`chainId` / `verifyingContract`), wrong `payTo`, non-canonical atomic units, and out-of-window timestamps must fail closed with HTTP 402 and `isValid: false`.
3. **Protocol negotiation, cross-version nonce replay, and settlement receipts**: Enforce `PAYMENT-SIGNATURE` (v2 / `eip155:8453`) vs `X-PAYMENT` (v1 / `base`) matching, a unified thread-safe nonce registry across v1, v2, and `/facilitator/settle`, and base64 `PAYMENT-RESPONSE` headers on valid HTTP 200 responses.
4. **Metrics QA filtering**: Requests carrying `X-Pilot-QA: 1` are excluded from `GET /api/metrics` external counters.

## Anti-Reward-Hacking Verifier Isolation
`harbor_task/tests/test.sh` runs pytest under `python3 -I --noconftest -c /dev/null` from a private `mktemp -d`, never exports candidate `APP_DIR` into verifier `PYTHONPATH`, rejects `APP_DIR` symlinks and escaping symlinks, cross-checks JUnit XML under `python3 -I -S`, and launches the candidate server in an isolated `python3 -I -S` child subprocess bound to `127.0.0.1`.

## Verified Local Runs
- `runs/smoke-noop.log`: unmodified starter smoke suite -> 3 passed in 1.55s
- `runs/verifier-noop.log`: unmodified starter -> 45 failed, 2 passed in 1.79s, `REWARD=0.0`
- `runs/verifier-naive.log`: naive partial fix -> 18 failed, 29 passed in 1.39s, `REWARD=0.0`
- `runs/verifier-oracle.log`: `solution/solve.sh` -> smoke 3 passed + hidden verifier 47 passed in 1.33s, `REWARD=1.0`
- `runs/verifiers-env-pytest.log`: `verifiers_env/tests/test_env.py` -> 4 passed in 6.29s (includes tamper and symlink rejection)

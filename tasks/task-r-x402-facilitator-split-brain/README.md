# Task R: x402 Facilitator Split-Brain (Harbor 1.4)

A 12-file Python stdlib async (`asyncio` + `sqlite3`) x402 payment gateway, facilitator, and multi-rail ledger benchmark task targeting Harbor 1.4 (`schema_version = "1.4"`) and `verifiers`.

## Coupled Defects Covered
1. Concurrent `Idempotency-Key` retry split-brain across gateway, facilitator, and SQLite ledger.
2. Ambiguous partial settlement timeout (`TIMEOUT_AMBIGUOUS`) requiring `PENDING_RECONCILIATION`, locked nonces, and deterministic status reconciliation.
3. Cross-chain and alias nonce replay across Base (`eip155:8453`) and Solana (`solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`) with domain-separated HMAC-SHA256 authorization signatures.
4. Exact integer/`Decimal` atomic-unit arithmetic and strict per-rail balance isolation (Base USDC 6 decimals, Solana USDC 6 decimals, Stripe USD 2 decimals) plus strict `payTo` (`0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`) and Base USDC contract (`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`) enforcement.
5. x402 v2 `PAYMENT-REQUIRED` `extensions.bazaar` and v1 `outputSchema.input` preservation on retry 402 responses, separate Stripe USD `card_fallback` (`https://buy.stripe.com/7sY00keoqbLN899282eZ20F`), and `X-Pilot-QA: 1` exclusion from `/api/metrics`.

## Layout
- `harbor_task/task.toml`: Harbor 1.4 manifest (`schema_version = "1.4"`).
- `harbor_task/instruction.md`: Agent prompt.
- `harbor_task/environment/Dockerfile`: Reproducible Python 3.12 container image.
- `harbor_task/environment/app/x402_splitbrain/`: 12-file starter package.
- `harbor_task/environment/app/tests/test_smoke.py`: Smoke suite passing on unmodified starter.
- `harbor_task/solution/solve.sh`: Deterministic oracle patch.
- `harbor_task/tests/test.sh` + `test_outputs.py`: Isolated `python3 -I -S` black-box verifier.
- `verifiers_env/`: `verifiers` Python environment wrapper and anti-tamper tests.
- `runs/`: Verbatim verification logs for smoke, null baseline (`0.0`), naive partial fix (`0.0`), oracle (`1.0`), and `verifiers_env`.

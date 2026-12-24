# Task J: Multi-Rail Ledger MVCC & Double-Spend Debugging

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` coding/security task targeting HUD DataVendor Rank #1.

## Scenario
`settlement_mvcc` is a multi-file Python standard-library HTTP and SQLite settlement service handling three strictly segregated rails:
- **Stripe USD** (2dp integer cents, card fallback `buy_url`: `https://buy.stripe.com/7sY00keoqbLN899282eZ20F`)
- **Base USDC** (6dp atomic micro-units, network `eip155:8453` / `base`, contract `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`, treasury `payTo`: `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`)
- **Tempo OUSD** (6dp atomic micro-units, network `tempo`)

Sequential USD smoke tests pass on the unmodified starter, while the isolated hidden verifier catches 4 coupled production defects:
1. Concurrent idempotency-key race, MVCC double-spend under parallel requests, and silent payload-mismatch replays instead of `409 IDEMPOTENCY_CONFLICT`.
2. Silent 6dp vs 2dp currency-unit conflation via `float * 100`, shared cross-rail account balances, missing `ASSET_MISMATCH` enforcement, and unvalidated Base USDC `payTo` addresses.
3. Non-atomic `POST /v1/settlements/batch` committing partial state and returning HTTP `200` instead of rolling back all items with deterministic `409`/`422` error envelopes.
4. `X-Pilot-QA: 1` traffic leaking into `GET /api/metrics` external counters.

## Layout
- `harbor_task/`: Harbor 1.4 task specification, starter server, oracle `solution/solve.sh`, and isolated `-I -S` verifier (`tests/test.sh`, `tests/test_outputs.py`).
- `verifiers_env/`: `verifiers`-compatible wrapper and isolation tests.
- `runs/`: Verbatim verification logs for smoke, no-op (`0.0`), naive partial fix (`0.0`), oracle (`1.0`), and `verifiers_env` pytest.

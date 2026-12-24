# task-j-ledger-mvcc-double-spend

Harbor 1.4 and `verifiers` environment for debugging an async multi-rail payment settlement service (Stripe USD 2dp, Base USDC 6dp, Tempo OUSD 6dp) with concurrent MVCC double-spend, idempotency-key races, currency-unit conflation, partial-commit HTTP 200 batch failures, and `X-Pilot-QA: 1` metrics leakage.

## Isolation Invariants
- Never exports candidate `APP_DIR` into verifier `PYTHONPATH`.
- Rejects symlinked `APP_DIR`, escaping symlinks inside `APP_DIR`, and candidate-local Python interpreters.
- Runs verifier pytest under `-I --noconftest -c /dev/null` and spawns the candidate HTTP server in an isolated `-I -S` child subprocess over ephemeral `127.0.0.1`.

# Task M: Multi-Currency Billing Webhook Worker (Harbor 1.4 + Verifiers)

Task ID: `epistemedeus/stripe-idempotency-currency-bug-debug`
Harbor Schema: `1.4`

## Overview

This task models a multi-file Python stdlib and SQLite billing webhook worker (`billing_webhook_worker/`) handling three currency rails:

- **JPY** (Stripe zero-decimal currency, scale `1`, 0 decimal places)
- **USD** (Stripe two-decimal currency, scale `100`, 2 decimal places)
- **USDC** (Base USDC six-decimal token, scale `1000000`, 6 decimal places, contract `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`, treasury `0x8904dF3DE6DFEe6a7C8cc38619d2f17806213Cee`, network `eip155:8453` / `base`)

Sequential USD smoke tests pass out of the box on the starter repository, while the hidden isolated verifier checks exact integer minor-unit accounting, per-currency ledger isolation, atomic SQLite idempotency and conflict detection, cumulative refund bounds, USDC routing validation, constant-time HMAC-SHA256 webhook signature and replay-window enforcement, x402 v2/v1 + Stripe USD fallback metadata separation, and `X-Pilot-QA: 1` metrics filtering.

## Layout

- `harbor_task/task.toml`: Harbor 1.4 task specification
- `harbor_task/instruction.md`: Agent prompt and engineering requirements
- `harbor_task/environment/Dockerfile`: Container build for `/app`
- `harbor_task/environment/app/`: Starter `billing_webhook_worker` package and `tests/test_smoke.py`
- `harbor_task/solution/solve.sh`: Reference oracle solution
- `harbor_task/tests/test.sh` + `harbor_task/tests/test_outputs.py`: Isolated black-box verifier harness (never exports candidate `APP_DIR` into verifier `PYTHONPATH`, validates non-symlink `APP_DIR` and child paths, runs pytest with `-I --noconftest -c /dev/null` from a private temporary directory, runs the candidate server in an isolated `python3 -I -S` child process, and cross-checks JUnit XML under `python3 -I -S`)
- `verifiers_env/`: Python `verifiers` environment wrapper and pytest suite
- `runs/`: Verbatim verification logs for smoke, no-op baseline (`0.0`), naive partial fix (`0.0`), oracle solution (`1.0`), and `verifiers_env`

## Local Verification Commands

```bash
# Smoke tests on starter
PYTHONPATH=harbor_task/environment/app pytest -v harbor_task/environment/app/tests/test_smoke.py

# Isolated Harbor verifier against starter (expects REWARD=0.0)
APP_DIR=harbor_task/environment/app VERIFIER_LOG_DIR=/tmp/task-m-noop bash harbor_task/tests/test.sh

# Verifiers environment suite (tests no-op 0.0, symlink/tamper rejection 0.0, oracle 1.0)
PYTHONPATH=verifiers_env/src pytest -v verifiers_env/tests/test_env.py
```

# nonse-02-sla-credit-reconciliation

Harbor 1.4 (`schema_version = "1.4"`) non-SE agentic work task for HUD DataVendor Rank #2 ($150,000 USD ceiling).

An Account Operations / Billing analyst agent works inside `/app` over the synthetic Meridian Industrial Supply Co. corpus (`meridian_data/`: company profile, 35 days of emails, chat, CRM, AP/AR ledger, support tickets, and policy documents) and must produce the October 2026 SLA credit reconciliation as of 2026-11-05 at `/app/output/sla_credit_reconciliation_2026-10.json`.

## Why it is hard

The governing policy `meridian_data/policies/sla_credit_policy.md` (CS-SLA-2026-03) couples several rules that a wall-clock shortcut gets wrong:

- 24x7 versus business-hours clocks (08:00 to 18:00 America/New_York, Monday to Friday), including tickets opened on a Friday afternoon and resolved on Monday.
- Pause windows (waiting on customer) subtracted from the counted clock.
- The earliest email or chat notice must precede maintenance by at least 48 hours. Moving the first chat notice one minute later changes eligibility.
- Custom contract riders applied only when confirmed by email from both VP Sales and Legal.
- Incident non-stacking: tickets sharing an `incident_id` earn one credit.
- Monthly credit cap, half-even rounding to the cent.
- Settlement by credit memo against the oldest open AR invoice when an open AR invoice is more than 30 days overdue, and the renewal-at-risk flag for renewals within 30 days after the as-of date.

## Layout

```
harbor_task/
  task.toml                  Harbor 1.4 metadata
  instruction.md             agent brief and output schema (no ground-truth answers)
  environment/Dockerfile     python:3.12-slim, copies app/ to /app
  environment/app/           meridian_data/{company_profile.json,data/,policies/}, output/
  solution/solve.sh          oracle
  tests/test.sh              hardened verifier harness
  tests/test_outputs.py      hidden verifier (49 tests)
verifiers_env/               verifiers wrapper and isolation tests
runs/                        hardening.log and historical logs
```

Only `company_profile.json`, `data/` and `policies/` from the corpus are copied into `environment/app/meridian_data/`. Developer reference files are not included.

## Anti-reward-hacking

- `tests/test.sh` unsets `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`, `PYTEST_ADDOPTS` and `PYTEST_PLUGINS`, and never exports the candidate `APP_DIR` into the verifier `PYTHONPATH`.
- It rejects a symlinked `APP_DIR` and any symlink inside `APP_DIR` (scan by `python3 -I -S`).
- pytest runs with `-I -c /dev/null --noconftest -p no:cacheprovider` from a private `mktemp -d`, reading the candidate only through `MERIDIAN_APP_DIR`.
- The private JUnit XML is cross-checked under `python3 -I -S` (exactly 49 tests, 0 failures, 0 errors, 0 skipped) before `1` is written to `${LOGS_DIR}/reward.txt`.
- The hidden verifier checks SHA256 integrity of all 13 immutable input files in `meridian_data/` and that no reference material is present.

## Local reproduction

Use Python 3.12 with the versions in [requirements.txt](harbor_task/environment/requirements.txt).
Harbor starts a separate verifier with networking disabled. Build the environment with
`--build-arg CORPUS=alternate` to select the second corpus. Use the same build for the agent and verifier.
The local wrapper suite tests both corpora and rejects replayed reports.

```bash
PY=$(command -v python3)

# no-op
W=$(mktemp -d /tmp/nonse02-noop-XXXX); cp -r harbor_task/environment/app/. "$W"/
APP_DIR="$W" LOGS_DIR="$W/logs" VERIFIER_PYTHON="$PY" bash harbor_task/tests/test.sh; echo "exit=$?"

# oracle
W=$(mktemp -d /tmp/nonse02-oracle-XXXX); cp -r harbor_task/environment/app/. "$W"/
APP_DIR="$W" bash harbor_task/solution/solve.sh
APP_DIR="$W" LOGS_DIR="$W/logs" VERIFIER_PYTHON="$PY" bash harbor_task/tests/test.sh; echo "exit=$?"

# verifiers_env
cd verifiers_env && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$PY" -m pytest -p no:cacheprovider -v tests/test_env.py
```

## Verification results

[Current results](runs/hardening.log) show 49/49 oracle checks passing on each corpus,
reward 0 for both empty submissions and all 4 targeted mutations, and 13 wrapper tests passing.
The other logs in `runs/` predate these changes.

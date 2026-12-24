# nonse-03-vendor-compliance-escalation

Harbor 1.4 (`schema_version = "1.4"`) non-SE agentic work task for HUD DataVendor Rank #2 (up to $150,000 USD ceiling).

## Overview

The agent acts as the Vendor Compliance and Procurement Risk analyst at Meridian Industrial Supply Co., a fictional company whose records are fully synthetic. It must complete the Q4 vendor compliance audit as of 2026-11-05 for all 27 vendors in `vendor_registry.jsonl`, following `policies/vendor_compliance_sop.md`, and write `/app/output/vendor_compliance_escalations_2026-11-05.json`.

The registry alone is not authoritative. Correct dispositions depend on:

- a renewed COI sent by email that Operations never recorded (SOP 2.2),
- bank-change requests from lookalike sender domains with no out-of-band callback (SOP 4.1),
- a legitimate bank change confirmed by callback in `#vendor-compliance` but not yet in the registry (SOP 4.2),
- split POs on one project within 10 calendar days that evade the USD 25,000.00 VP approval threshold (SOP 5.2),
- spend-tiered COI minimums (SOP 2.1), the 15 calendar day COI grace period (SOP 2.3), and the W-8BEN-E three-year expiry with 30 percent withholding (SOP 3.2, 3.3),
- the action precedence order and routing matrix (SOP 6).

Eight vendors carry planted edge cases; the rest are `COMPLIANT_NO_ACTION`, including one vendor just below the USD 100,000.00 YTD spend tier boundary.

## Layout

```
harbor_task/
  task.toml
  instruction.md
  environment/Dockerfile
  environment/app/meridian_data/{company_profile.json,data/,policies/}
  environment/app/output/.gitkeep
  solution/solve.sh
  tests/test.sh
  tests/test_outputs.py
verifiers_env/
  pyproject.toml, README.md
  src/nonse_03_vendor_compliance_escalation/{__init__,grader,taskset}.py
  tests/test_env.py
runs/
  verifier-noop.log, verifier-naive.log, verifier-oracle.log, verifiers-env-pytest.log
```

Only `company_profile.json`, `data/`, and `policies/` from the corpus are shipped in the agent environment. Developer reference files, the corpus generator, the reference engine, and the corpus verifier are not included.

## Verifier hardening

- `tests/test.sh` unsets `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`, `PYTEST_ADDOPTS`, `PYTEST_PLUGINS`, and `PYTHONINSPECT`. The candidate `APP_DIR` is never placed on the verifier `PYTHONPATH`; it reaches `test_outputs.py` only as the `MERIDIAN_APP_DIR` data path.
- A symlinked `APP_DIR`, or any symlink anywhere inside `APP_DIR`, is rejected by a `python3 -I -S` scan.
- The verifier Python must be an absolute, pytest-capable interpreter outside `APP_DIR`.
- `test_outputs.py` is copied into a private `mktemp -d`; pytest runs with `-I -c /dev/null --noconftest -p no:cacheprovider`.
- The private JUnit XML is cross-checked under `python3 -I -S` (`tests >= 25`, 0 failures, 0 errors, 0 skipped).
- `test_outputs.py` checks the SHA256 of all 13 immutable input files and rejects a symlinked output file.
- Reward is binary: `1.0` only when every test passes, otherwise `0.0`, written to `${LOGS_DIR}/reward.txt` (fallback `${VERIFIER_LOG_DIR}`, default `/logs/verifier`).

## Local reproduction

```bash
TT=/workspace/plan40-20261224/w10-datavendor-non-se/nonse-03-vendor-compliance-escalation
PY=/workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3

# no-op
W=$(mktemp -d); cp -r $TT/harbor_task/environment/app/. $W/app/
APP_DIR=$W/app LOGS_DIR=$W/logs VERIFIER_PYTHON=$PY bash $TT/harbor_task/tests/test.sh; cat $W/logs/reward.txt

# oracle
APP_DIR=$W/app bash $TT/harbor_task/solution/solve.sh
APP_DIR=$W/app LOGS_DIR=$W/logs VERIFIER_PYTHON=$PY bash $TT/harbor_task/tests/test.sh; cat $W/logs/reward.txt

# verifiers_env
cd $TT/verifiers_env && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src $PY -m pytest -v -p no:cacheprovider tests/test_env.py
```

## Results (see runs/)

| Run | Tests | Reward |
|---|---|---|
| no-op | 2 passed, 34 errors | 0.0 |
| naive registry-only | 12 passed, 24 failed (pass ratio 0.333) | 0.0 |
| oracle | 36 passed | 1.0 |
| verifiers_env | 10 passed | n/a |

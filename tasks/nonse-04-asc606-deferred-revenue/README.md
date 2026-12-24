# nonse-04-asc606-deferred-revenue

Harbor 1.4 (`schema_version = "1.4"`) non-SE agentic work task for HUD DataVendor Rank #2 ($150,000 USD ceiling).

A revenue accounting agent works inside `/app` over the synthetic Helios Cloud Analytics Inc. records (22 multi-element SaaS contracts in USD, EUR, GBP, and CAD, billings and credit memos, amendment and concession emails, delivery milestones, and Q4 2026 FX rates). It must apply `policies/asc606_revrec_policy.md` (Document ID FIN-REV-ASC606-2026-03) for the Q4 2026 close at 2026-12-31 and write `/app/output/asc606_q4_2026_reconciliation.json`.

## Why it is hard

The contract file alone is not enough. Correct figures need cross-file evidence and precise accounting rules:

- Deferred revenue is a non-monetary liability translated at the historical billing spot rate, or the earlier cash receipt spot rate (HCA-C-1020), never at the 2026-12-31 closing rate.
- Non-distinct implementation is bundled with the platform and recognized ratably (HCA-C-1003, HCA-C-1019), while distinct implementation is recognized at go-live signoff, and a signoff scheduled for 2027 is not recognized (HCA-C-1011).
- Discounted bundles are allocated by relative SSP across obligations with different recognition patterns (HCA-C-1004, HCA-C-1016).
- Sales-only concessions and the credit memo they produced are ignored (HCA-C-1005, HCA-C-1015), while a Controller-approved concession is a cumulative catch-up (HCA-C-1017, HCA-C-1008).
- A Controller-approved term extension is a prospective reallocation, not a catch-up (HCA-C-1007); an add-on priced at SSP is a separate contract (HCA-C-1009).
- Early termination recognizes the remaining consideration less the approved refund (HCA-C-1010).
- Exact calendar-day proration, not 30/360; delayed provisioning moves the service start (HCA-C-1018).
- Tiered marginal usage overage and contract assets translated at monthly average rates (HCA-C-1013, HCA-C-1014, HCA-C-1021).

## Layout

```
harbor_task/
  task.toml
  instruction.md
  environment/Dockerfile
  environment/app/enterprise_data/{company_profile.json,data/,policies/}
  environment/app/output/            (empty)
  solution/solve.sh                  (oracle, derives the answer from enterprise_data)
  tests/test.sh                      (hardened harness)
  tests/test_outputs.py              (hidden verifier, 33 tests)
verifiers_env/                       (verifiers wrapper, 15 tests)
runs/                                (verbatim logs)
```

## Anti-reward-hacking

- `tests/test.sh` unsets `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`, `PYTEST_ADDOPTS`, `PYTEST_PLUGINS`, `PYTHONINSPECT` and never puts `APP_DIR` on the verifier `PYTHONPATH`.
- Rejects a symlinked `APP_DIR` and any symlink inside `APP_DIR` (scan under `python3 -I -S`).
- Rejects planted `sitecustomize.py`, `usercustomize.py`, `conftest.py`, `pytest.py`, and pytest config files in `APP_DIR`.
- Runs pytest with `-I -c /dev/null --noconftest -p no:cacheprovider` from a private `mktemp -d`, passing `ENTERPRISE_APP_DIR`.
- Cross-checks private JUnit XML under `python3 -I -S` (tests >= 25, 0 failures, 0 errors, 0 skipped).
- The verifier checks SHA256 of all 7 `enterprise_data/` input files and rejects duplicate JSON keys, non-integer cents, and unknown contracts.
- Reward is binary: `1.0` or `0.0` in `${LOGS_DIR}/reward.txt`.

## Local reproduction

```bash
P=/workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3
T=$PWD   # nonse-04-asc606-deferred-revenue

# no-op
W=$(mktemp -d); cp -r $T/harbor_task/environment/app/. $W/; L=$(mktemp -d)
APP_DIR=$W LOGS_DIR=$L VERIFIER_PYTHON=$P bash $T/harbor_task/tests/test.sh; cat $L/reward.txt   # 0.0

# oracle
APP_DIR=$W bash $T/harbor_task/solution/solve.sh
APP_DIR=$W LOGS_DIR=$L VERIFIER_PYTHON=$P bash $T/harbor_task/tests/test.sh; cat $L/reward.txt   # 1.0

# verifiers_env
cd $T/verifiers_env && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src $P -m pytest -v -p no:cacheprovider tests/test_env.py
```

## Verified results

| Run | Pytest | Reward |
|---|---|---|
| no-op (output missing) | 1 failed, 1 passed, 31 errors | 0.0 |
| naive shortcut | 28 failed, 5 passed (5/33 = 0.1515) | 0.0 |
| oracle | 33 passed | 1.0 |
| verifiers_env | 15 passed | n/a |

See `runs/` for verbatim logs.

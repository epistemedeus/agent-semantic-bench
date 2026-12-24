# nonse-01-ap-three-way-match

Harbor 1.4 (`schema_version = "1.4"`) non-SE agentic work task for HUD DataVendor Rank #2 ($150,000 USD ceiling).

An Accounts Payable operations agent works inside `/app` over the synthetic Meridian Industrial Supply Co. corpus (35 days of ledger, PO, dock receipt, email, chat, vendor master, and FX records). It must apply `policies/ap_three_way_match_sop.md` (FIN-AP-3WM-2026-04) to the 11 open or pending AP invoices for the 2026-11-05 payment run and write `/app/output/ap_batch_reconciliation_2026-11-05.json`.

## Why it is hard

The ledger and PO alone are not enough. Correct decisions need cross-channel evidence:

- Dual price tolerance: a line must pass both the 2.0 percent test and the USD 150.00 extended test (BRS-0904 passes percent, fails extended).
- Informal approval: a buyer chat promise does not replace a Controller-approved PO amendment (GBF-2217), while a valid Controller amendment does change the comparison price (KR-77310).
- FOB terms: damaged units are not payable under FOB destination (MT-5519) but stay payable under FOB origin with a documented carrier claim (DW-3088).
- Early-pay clock starts at the later of invoice date and last receipt date; KR-77310 has 2/10 terms but the window has expired.
- CAD invoice converted at the issue-date rate with round half-even (618250.50 becomes 618250).
- Revision-suffix duplicate of an already paid invoice (INV-482-R vs INV-00482).
- Lookalike-domain bank-change email with no callback verification holds NFW-6621.

## Layout

```
harbor_task/
  task.toml
  instruction.md
  environment/Dockerfile
  environment/app/meridian_data/{company_profile.json,data/,policies/}
  environment/app/output/            (empty)
  solution/solve.sh                  (oracle, derives the answer from meridian_data)
  tests/test.sh                      (hardened harness)
  tests/test_outputs.py              (hidden verifier, 66 tests)
verifiers_env/                       (verifiers wrapper, 13 tests)
runs/                                (verbatim logs)
```

Only `company_profile.json`, `data/`, and `policies/` from the corpus are copied into the agent environment. `dev_reference/`, `generate_corpus.py`, `reference_engine.py`, and `verify_corpus.py` are never copied.

## Anti-reward-hacking

- `tests/test.sh` unsets `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`, `PYTEST_ADDOPTS`, `PYTEST_PLUGINS` and never puts `APP_DIR` on the verifier `PYTHONPATH`.
- Rejects a symlinked `APP_DIR` and any symlink inside `APP_DIR` (scan under `python3 -I -S`).
- Rejects planted `sitecustomize.py`, `usercustomize.py`, `conftest.py`, `pytest.py`, and pytest config files in `APP_DIR`.
- Runs pytest with `-I -c /dev/null --noconftest -p no:cacheprovider` from a private `mktemp -d`, passing `MERIDIAN_APP_DIR`.
- Cross-checks private JUnit XML under `python3 -I -S` (tests >= 25, 0 failures, 0 errors, 0 skipped).
- The verifier checks SHA256 of all 13 `meridian_data/` input files and rejects duplicate JSON keys, non-integer cents, and out-of-scope invoices.
- Reward is binary: `1.0` or `0.0` in `${LOGS_DIR}/reward.txt`.

## Local reproduction

```bash
P=/workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3
T=$PWD   # nonse-01-ap-three-way-match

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
| no-op (output missing) | 1 failed, 1 passed, 64 errors | 0.0 |
| naive shortcut | 40 failed, 26 passed (26/66 = 0.3939) | 0.0 |
| oracle | 66 passed | 1.0 |
| verifiers_env | 13 passed | n/a |

See `runs/` for verbatim logs.

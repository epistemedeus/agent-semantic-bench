# nonse-07-cloud-finops-ri-reconciliation

Harbor 1.4 (`schema_version = "1.4"`) non-SE agentic work task for HUD DataVendor Rank #2 ($150,000 USD ceiling).

A Cloud FinOps analyst works inside `/app` over the synthetic Stratos Data Systems Inc. records (`@stratos-sys.example`) and reconciles November 2026 (30 days, 720 hours) AWS Reserved Instances, one AWS Compute Savings Plan, and GCP Committed Use Discounts against usage, cost-center chargebacks, EDP credits, and cloud invoices. The governing document is `enterprise_data/policies/finops_reconciliation_sop.md` (FIN-CLOUD-RECON-2026-11). The answer is written to `/app/output/finops_nov_2026_reconciliation.json`.

## Dataset (100 percent synthetic)

- `data/commitments.jsonl`: 14 commitments across AWS Regional and Zonal RIs, one convertible RI, a Compute Savings Plan, and GCP resource-based and spend-based CUDs.
- `data/hourly_usage_summary.jsonl`: 829 daily usage rows across CC-CORE, CC-ML, CC-DATA, CC-EDGE, CC-SEC, CC-SANDBOX, AWS and GCP regions, Linux and Windows, default and dedicated tenancy, sizes large to 4xlarge.
- `data/cloud_invoices.jsonl`: 13 AWS and GCP invoice lines, including Marketplace charges, an EDP credit, a duplicated Business Support fee, and an unapplied GCP SLA credit line.
- `data/finops_emails.jsonl`: 7 emails (EDP scope, sharing priority and waste rule, convertible RI exchange terms, GCP credit memo, duplicate support fee).
- `data/chat_finops.jsonl`: 9 messages (rogue dedicated tenancy launch in CC-ML, Windows SQL host, zonal RI size behavior).
- `company_profile.json`, `policies/finops_reconciliation_sop.md`.

## Why it is hard

- Regional RI and resource CUD size flexibility uses normalization factors large=4, xlarge=8, 2xlarge=16, 4xlarge=32; zonal RIs match exact size and zone only (CMT-02, CMT-06, CMT-14).
- Windows usage matches only the Windows RI (CMT-04), and the dedicated tenancy CC-ML appliance cannot consume default tenancy RIs (CMT-01).
- The exchange confirmation sets the date and terms for CMT-03. The alternate corpus changes the date, hourly rate and GCP credit.
- Shared commitments cover the owner first, then other cost centers by priority; unused waste is charged to the owning cost center, not pro rata.
- The Savings Plan applies after RIs, highest discount first.
- EDP 12 percent applies only to first-party AWS charges, never Marketplace.
- The default invoices show a duplicated support fee (27,500 cents), an EDP shortfall (2,500 cents) and an unapplied GCP credit memo (19,725 cents). Evidence is checked per row.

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
  tests/test_outputs.py              (hidden verifier, 63 tests)
verifiers_env/                       (verifiers wrapper, 17 tests)
runs/                                (hardening.log and historical logs)
```

## Anti-reward-hacking

- `tests/test.sh` unsets `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`, `PYTEST_ADDOPTS`, `PYTEST_PLUGINS`, `PYTHONINSPECT` and never puts `APP_DIR` on the verifier `PYTHONPATH`.
- Rejects a symlinked `APP_DIR` and any symlink inside `APP_DIR` (scan under `python3 -I -S`).
- Rejects planted `sitecustomize.py`, `usercustomize.py`, `conftest.py`, `pytest.py`, and pytest config files in `APP_DIR`.
- Runs pytest with `-I -c /dev/null --noconftest -p no:cacheprovider` from a private `mktemp -d`, passing `FINOPS_APP_DIR`.
- Cross-checks private JUnit XML under `python3 -I -S` (exactly 63 tests, 0 failures, 0 errors, 0 skipped).
- The verifier checks SHA256 of all 7 `enterprise_data/` input files and rejects duplicate JSON keys, non-integer cents, and unknown evidence IDs.
- Reward is binary: `1` or `0` in `${LOGS_DIR}/reward.txt`.

## Local reproduction

Use Python 3.12 with the versions in [requirements.txt](harbor_task/environment/requirements.txt).
Harbor starts a separate verifier with networking disabled. Build the environment with
`--build-arg CORPUS=alternate` to select the second corpus. Use the same build for the agent and verifier.
The local wrapper suite tests both corpora and rejects replayed reports.

```bash
P=$(command -v python3)
T=$PWD   # nonse-07-cloud-finops-ri-reconciliation

W=$(mktemp -d); cp -r $T/harbor_task/environment/app/. $W/; L=$(mktemp -d)
APP_DIR=$W LOGS_DIR=$L VERIFIER_PYTHON=$P bash $T/harbor_task/tests/test.sh; cat $L/reward.txt   # 0

APP_DIR=$W bash $T/harbor_task/solution/solve.sh
APP_DIR=$W LOGS_DIR=$L VERIFIER_PYTHON=$P bash $T/harbor_task/tests/test.sh; cat $L/reward.txt   # 1

cd $T/verifiers_env && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src $P -m pytest -v -p no:cacheprovider tests/test_env.py
```

## Verification results

[Current results](runs/hardening.log) show 63/63 oracle checks passing on each corpus,
reward 0 for both empty submissions and all 8 targeted mutations, and 17 wrapper tests passing.
The other logs in `runs/` predate these changes.

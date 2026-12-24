# nonse-07-cloud-finops-ri-reconciliation (verifiers_env)

Isolated Python `verifiers` environment wrapper for the Harbor 1.4 task `epistemedeus/nonse-07-cloud-finops-ri-reconciliation`.

## Isolation guarantees

- Invokes `harbor_task/tests/test.sh` with a sanitized environment.
- Never exports candidate `APP_DIR` into verifier `PYTHONPATH`.
- The harness rejects a symlinked `APP_DIR`, any symlink inside `APP_DIR`, and planted `sitecustomize.py`, `conftest.py`, or `pytest.py` hooks.
- The hidden verifier checks SHA256 of every `enterprise_data/` input file, so modified inputs score 0.0.

## Run

```bash
cd verifiers_env
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m pytest -v -p no:cacheprovider tests/test_env.py
```

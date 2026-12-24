# nonse-02-sla-credit-reconciliation (verifiers_env)

Isolated Python `verifiers` environment wrapper for Harbor 1.4 task `epistemedeus/nonse-02-sla-credit-reconciliation`.

`load_environment()` returns an environment whose single task grades a candidate `/app` workspace by invoking `harbor_task/tests/test.sh` in a sanitized subprocess.

## Isolation guarantees

- The candidate `APP_DIR` is never exported into the verifier `PYTHONPATH`.
- `PYTHONPATH`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONHOME`, `PYTEST_ADDOPTS` and `PYTEST_PLUGINS` are not passed to the verifier.
- A symlinked `APP_DIR`, any symlink inside `APP_DIR`, modified `meridian_data/` inputs, and planted `sitecustomize.py`, `conftest.py` or `pytest.py` files cannot earn reward.

## Run

```bash
cd verifiers_env
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3 -m pytest -p no:cacheprovider -v tests/test_env.py
```

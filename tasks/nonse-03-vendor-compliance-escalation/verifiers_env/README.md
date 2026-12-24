# verifiers_env for nonse-03-vendor-compliance-escalation

Thin wrapper that grades a candidate `/app` workspace by invoking
`harbor_task/tests/test.sh` in a clean environment. The candidate directory is
passed only as `APP_DIR` and is never added to the verifier `PYTHONPATH`.

Run the environment tests:

```bash
cd verifiers_env
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src /workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3 -m pytest -v -p no:cacheprovider tests/test_env.py
```

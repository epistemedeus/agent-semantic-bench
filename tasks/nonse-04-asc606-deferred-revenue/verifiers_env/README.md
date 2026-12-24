# nonse-04-asc606-deferred-revenue (verifiers_env)

Isolated Python verifiers environment wrapper for the Harbor 1.4 task epistemedeus/nonse-04-asc606-deferred-revenue.

## Isolation guarantees

- Invokes harbor_task/tests/test.sh with a sanitized environment.
- Never exports candidate APP_DIR into verifier PYTHONPATH.
- The harness rejects a symlinked APP_DIR, any symlink inside APP_DIR, and planted sitecustomize.py, conftest.py, or pytest.py hooks.
- The hidden verifier checks SHA256 of every enterprise_data/ input file, so modified inputs score 0.0.

## Run

~~~bash
cd verifiers_env
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -v -p no:cacheprovider tests/test_env.py
~~~

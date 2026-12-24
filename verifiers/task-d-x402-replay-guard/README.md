# task-d-x402-replay-guard (verifiers environment)

Isolated black-box `verifiers`-compatible wrapper around the Harbor 1.4 `x402_guard` HTTP 402 payment-verification debugging task.

## Security Isolation

- `grade_workspace()` invokes `harbor_task/tests/test.sh` without ever exporting candidate `APP_DIR` into the verifier `PYTHONPATH`.
- `test.sh` rejects `APP_DIR` symlinks, rejects symlinks inside `APP_DIR`, rejects fake or relative Python interpreters, and executes pytest in isolated mode (`-I`) from a private temporary directory.
- The hidden verifier launches the candidate server as an isolated `-I -S` child subprocess on an ephemeral `127.0.0.1` port and tests all five security defects strictly over raw HTTP.

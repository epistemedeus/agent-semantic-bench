# task-h-zero-downtime-migration (verifiers_env)

Isolated `verifiers`-compatible environment wrapper for Task H (Zero-Downtime Expand/Contract Migration Debugging).

## Grading Isolation

- Invokes `../harbor_task/tests/test.sh` with a sanitized `PATH` and an isolated `VERIFIER_LOG_DIR`.
- Candidate `APP_DIR` is never added to the verifier `PYTHONPATH`.
- Rejects symlinked `APP_DIR`, escaping symlinks inside `APP_DIR`, and candidate-local fake Python interpreters.
- Launches the candidate HTTP service in a separate `-I -S` subprocess bound to an ephemeral `127.0.0.1` port with a fresh temporary SQLite database.

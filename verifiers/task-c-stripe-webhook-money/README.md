# task-c-stripe-webhook-money (verifiers environment)

Isolated black-box `verifiers` environment wrapping the Harbor 1.4 `task-c-stripe-webhook-money` coding and debugging task.

## Grading Invariants
- Never exports candidate `APP_DIR` into the verifier `PYTHONPATH`.
- Rejects `APP_DIR` symlinks and symlinks inside `APP_DIR` that escape `APP_DIR`.
- Runs pytest in isolated mode (`-I`) from a private temporary directory and launches the candidate server in an isolated child process (`-I -S`) over loopback HTTP.
- Produces binary reward `1.0` iff all hidden adversarial HTTP tests pass with zero failures, errors, or skips; otherwise `0.0`.

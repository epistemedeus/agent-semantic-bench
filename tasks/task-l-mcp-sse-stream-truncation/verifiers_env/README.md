# task-l-mcp-sse-stream-truncation (verifiers_env)

Isolated `verifiers` environment wrapper for Harbor 1.4 task `epistemedeus/mcp-sse-stream-truncation`.

- `load_environment()` returns an environment exposing `.taskset` and `.score(app_dir)`.
- Grading delegates to `harbor_task/tests/test.sh`, which runs under `python3 -I` with candidate `APP_DIR` excluded from verifier `PYTHONPATH` and server subprocesses isolated under `python3 -I -S`.

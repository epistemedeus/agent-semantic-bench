# task-o-mcp-dns-rebinding-ssrf (verifiers_env)

Isolated `verifiers` environment wrapper for Task O (`epistemedeus/mcp-dns-rebinding-ssrf`).

## Isolation Guarantee
- Candidate `APP_DIR` is never added to the verifier `PYTHONPATH`.
- Symlinked `APP_DIR` and symlinks escaping `APP_DIR` are rejected with `reward = 0.0`.
- Verifier pytest executes in isolated mode (`python3 -I -m pytest -c /dev/null --noconftest`) from a private temporary directory while the candidate proxy server runs in an isolated `python3 -I -S` child process.

## Running Tests
```bash
PYTHONPATH=src pytest -v tests/test_env.py
```

# Task O: Remote MCP Tool Proxy SSRF, DNS Rebinding, and Redirect-Chain Security Debugging

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` task targeting HUD DataVendor Rank #1 (Coding and Security Debugging).

## Task Summary
- **Task ID:** `epistemedeus/mcp-dns-rebinding-ssrf`
- **Stack:** Python 3.12 standard library multi-file Remote MCP Tool Proxy (`mcp_ssrf_proxy/`)
- **Defect Cluster:**
  1. Naive hostname string checks bypassed by IPv4-mapped IPv6 (`[::ffff:169.254.169.254]`, `[::ffff:7f00:1]`), IPv6 link-local/ULA/loopback/NAT64/6to4, non-canonical IPv4 encodings (decimal integer, hex, octal, shortened), CGNAT (`100.64.0.0/10`), non-HTTP schemes (`gopher://`, `ftp://`, `file://`), and userinfo/backslash authority confusion.
  2. Double DNS resolution (TOCTOU DNS rebinding) allowing the second connect-time lookup to reach internal cloud metadata endpoints and return HTTP 200.
  3. Unvalidated multi-hop HTTP redirect chains (`301`, `302`, `303`, `307`, `308`) pivoting to internal metadata, IPv4-mapped IPv6, integer IPs, or disallowed schemes, plus unbounded redirect depth.
  4. `X-Pilot-QA: 1` request pollution in `GET /api/metrics` external counters.

## Verification Artifacts
All verbatim verification logs are saved under `runs/`:
- `runs/smoke-noop.log`: Local smoke suite passing on unmodified starter.
- `runs/verifier-noop.log`: Isolated hidden verifier on unmodified starter (`REWARD=0.0`).
- `runs/verifier-naive.log`: Isolated hidden verifier on a naive partial fix blocking IPv4 private strings without DNS pinning or redirect re-validation (`REWARD=0.0`).
- `runs/verifier-oracle.log`: Isolated hidden verifier after `solution/solve.sh` (`REWARD=1.0`).
- `runs/verifiers-env-pytest.log`: `verifiers_env` end-to-end isolation, tamper, symlink, no-op, and oracle tests.
- `runs/mcp-store-gate-scan.log`: Live `tools/list` strict scan via `mcp-store-gate check --strict` (`0` errors, `0` warnings).

## Local Re-Run Commands
```bash
PY=/workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3
PYTHONPATH=harbor_task/environment/app "$PY" -m pytest -v harbor_task/environment/app/tests/test_smoke.py
APP_DIR="$(pwd)/harbor_task/environment/app" VERIFIER_PYTHON="$PY" VERIFIER_LOG_DIR=/tmp/task-o-noop bash harbor_task/tests/test.sh
PYTHONPATH=verifiers_env/src "$PY" -m pytest -v verifiers_env/tests/test_env.py
```

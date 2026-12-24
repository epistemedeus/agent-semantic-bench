# Task I: OAuth 2.0 PRM Reverse-Proxy Origin Confusion and Cross-Tenant Replay (MCP)

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` security-debugging task targeting HUD DataVendor Rank #1 (Coding).

## Overview

A multi-file Python stdlib OAuth 2.0 Protected Resource Metadata (RFC 9728) and Resource Indicators (RFC 8707) multi-tenant MCP HTTP server (`prm_origin_mcp/`) runs behind a reverse proxy that strips `/mcp` and forwards `X-Proxy-Secret`, `X-Forwarded-Proto`, `X-Forwarded-Host`, and `X-Forwarded-Prefix`.

Direct local smoke tests (`pytest tests/test_smoke.py`) pass on the unmodified starter codebase, while hidden black-box verification exercises four coupled production defects:

1. Reverse-proxy `/mcp` prefix-stripping resource indicator reconstruction and constant-time `X-Proxy-Secret` trust enforcement.
2. Exact canonical RFC 8707 token audience validation blocking cross-tenant (`alpha` to `beta`) and prefix-collision (`alpha` to `alpha-admin`) replay.
3. Trailing-slash canonicalization paired with strict HTTP 400 rejection of `%2F`, `%2E`, dot segments, and backslashes.
4. Unauthenticated `/healthz` and `/readyz` preservation, `X-Pilot-QA: 1` exclusion from `/api/metrics`, and MCP Store-Gate compliant `tools/list` schemas.

## Verifier Isolation

- `harbor_task/tests/test.sh` runs pytest under `-I --noconftest -c /dev/null` from a private `mktemp -d` directory and never exports candidate `APP_DIR` into verifier `PYTHONPATH`.
- Symlinked `APP_DIR`, escaping symlinks inside `APP_DIR`, and candidate-local Python interpreters are rejected with reward `0.0`.
- The candidate HTTP server executes in an isolated `python3 -I -S` child subprocess bound to ephemeral `127.0.0.1:0`.

## Verification Logs

- `runs/smoke-noop.log`
- `runs/verifier-noop.log`
- `runs/verifier-naive.log`
- `runs/verifier-oracle.log`
- `runs/mcp-store-gate-scan.log`
- `runs/verifiers-env-pytest.log`

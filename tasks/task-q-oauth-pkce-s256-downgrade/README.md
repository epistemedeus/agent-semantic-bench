# Task Q: OAuth 2.1 MCP Authorization Server PKCE S256 Downgrade and RFC 8707 Resource Binding

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` security-debugging task targeting HUD DataVendor Rank #1 (Coding).

## Overview

A multi-file Python stdlib OAuth 2.1 authorization server and protected MCP resource server (`oauth_pkce_mcp/`) issues bearer tokens for two canonical resources, `https://mcp-a.example/mcp` and `https://mcp-b.example/mcp`.

Direct local smoke tests (`pytest tests/test_smoke.py`) pass on the unmodified starter codebase, while hidden black-box verification exercises these coupled production defects:

1. PKCE downgrade: `code_challenge_method=plain`, missing method, and missing `code_challenge` are accepted, and verifier length and charset are unchecked.
2. Authorization code lifecycle: codes are replayable, survive failed verifier attempts, and are not bound to `client_id`, exact `redirect_uri`, or expiry.
3. RFC 8707 resource binding: `resource` is ignored on authorization and token exchange, and tokens carry a wildcard audience.
4. MCP audience enforcement: protected endpoints accept tokens minted for the other resource.
5. `X-Pilot-QA: 1` requests pollute `/api/metrics` external counters.

The oracle in `harbor_task/solution/solve.sh` enforces S256 only, strict verifier syntax with constant-time comparison, single-use codes, exact client and redirect binding, canonical allowlisted resource indicators, exact audience binding, QA exclusion, and Store-Gate compliant tool schemas.

## Verifier Isolation

- `harbor_task/tests/test.sh` runs pytest under `-I --noconftest -c /dev/null` from a private `mktemp -d` directory and never exports candidate `APP_DIR` into verifier `PYTHONPATH`.
- Symlinked `APP_DIR`, escaping symlinks inside `APP_DIR`, and candidate-local Python interpreters are rejected with reward `0.0`.
- The private JUnit XML is cross-checked under `python3 -I -S` for at least 30 tests and zero failures, errors, or skips.
- The candidate HTTP server executes in an isolated `python3 -I -S` child subprocess bound to ephemeral `127.0.0.1:0`.

## Verification Logs

- `runs/smoke-noop.log`
- `runs/verifier-noop.log`
- `runs/verifier-naive.log` (rejects `plain` on `/oauth/authorize` only)
- `runs/verifier-oracle.log`
- `runs/mcp-store-gate-scan.log`
- `runs/verifiers-env-pytest.log`

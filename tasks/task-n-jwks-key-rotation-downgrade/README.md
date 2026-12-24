# Task N: Ed25519 JWKS Receipt Verifier Downgrade, kid-Confusion, and Cache Poisoning

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` security-debugging benchmark environment targeting HUD DataVendor Rank #1 (Coding/Science).

## Overview

`jwks_receipt_verifier` is a zero-dependency Python stdlib HTTP service that verifies compact JWS receipts signed with RFC 8032 Ed25519 keys fetched from upstream JWKS endpoints. Unit smoke tests pass out of the box, while the isolated 39-test adversarial verifier catches four coupled production defects:

1. **Algorithm Downgrade and Confusion:** `alg: "none"` / mixed-case / missing `alg`, HS256 asymmetric-to-symmetric HMAC confusion using raw Ed25519 public key bytes as the secret, embedded `jwk` / `jku` / `x5u` header injection, `crit` extension bypass, and RFC 8032 malleable signatures (`S >= L`).
2. **`kid`-Confusion and Cross-Issuer Isolation:** flat `kid` cache allowing cross-issuer overwrites and key borrowing, first-key fallback on missing or unknown `kid`, whitespace/path-traversal/Unicode-homoglyph `kid` collisions, missing claim checks (`iss`, `aud`, `exp`, `nbf`, `iat`, `receipt_id`), and acceptance of revoked or expired JWKs.
3. **Stale Key Cache Poisoning During Rotation:** SSRF via dynamic `iss` or `jku` URLs, cache wipeout on upstream HTTP 500/404/empty/malformed/duplicate-`kid` responses, missing single-flight refresh with cooldown on cache-miss `kid`, and failure to evict removed keys after rotation or TTL expiry.
4. **Metrics Isolation:** `X-Pilot-QA: 1` probe requests polluting `/api/metrics` external counters.

## Layout

- `harbor_task/task.toml`: Harbor 1.4 manifest (`schema_version = "1.4"`).
- `harbor_task/instruction.md`: Candidate task specification.
- `harbor_task/environment/`: Dockerfile and starter `jwks_receipt_verifier` repo + passing unit smoke tests.
- `harbor_task/solution/solve.sh`: Verified oracle fix.
- `harbor_task/tests/`: Isolated `test.sh` harness and 39-test black-box `test_outputs.py`.
- `verifiers_env/`: `verifiers`-compatible Python package and end-to-end tests.
- `runs/`: Verbatim verification logs (smoke, null baseline, naive partial fix, oracle, and `verifiers_env`).

## Anti-Reward-Hacking Isolation

- Candidate `APP_DIR` is never exported into verifier `PYTHONPATH`.
- Symlinked `APP_DIR` and any symlinks inside `APP_DIR` are rejected under `python3 -I -S`.
- Verifier pytest runs under `python3 -I --noconftest -c /dev/null` from a private `mktemp -d` directory with JUnit XML cross-checked under `python3 -I -S`.
- Candidate HTTP server runs in an isolated `python3 -I -S` child subprocess on an ephemeral `127.0.0.1` port.

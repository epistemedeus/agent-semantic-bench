# Task N: Fix Ed25519 JWKS Receipt Verifier Downgrade, kid-Confusion, and Cache Poisoning Bugs

## Background

The repository in `/app` implements `jwks_receipt_verifier`, a Python stdlib HTTP service that verifies compact JWS payment and audit receipts signed with RFC 8032 Ed25519 keys fetched from upstream JWKS endpoints.

Unit smoke tests (`pytest tests/test_smoke.py`) pass on the starter code, but the verifier has multiple production security and reliability defects across `jwks_receipt_verifier/verifier.py`, `jwks_receipt_verifier/jwks_cache.py`, and `jwks_receipt_verifier/metrics.py`.

## Service Endpoints

- `GET /healthz` -> HTTP 200 `{"status": "ok"}`
- `GET /api/metrics` -> HTTP 200 JSON counters (`requests_total`, `verify_ok`, `verify_failed`, `jwks_refreshes`, `jwks_refresh_errors`)
- `POST /api/verify-receipt` -> accepts JSON `{"receipt": "<compact-jws>"}`; returns HTTP 200 `{"valid": true, "issuer": ..., "kid": ..., "receipt_id": ..., "claims": ...}` for valid receipts, HTTP 400 for malformed JSON request bodies, and HTTP 401 `{"valid": false, "error": "...", "detail": "..."}` for rejected receipts.

## Required Fixes

### 1. Strict EdDSA Algorithm Enforcement and Header Hardening (`verifier.py`)
- Require an exact 3-segment ASCII compact JWS with strict unpadded canonical base64url segments and JSON object header and payload.
- Strictly require `header["alg"] == "EdDSA"` (exact case-sensitive match). Reject `"none"`, `"None"`, `"NONE"`, missing `alg`, `"HS256"`, `"RS256"`, `"ES256"`, or any other algorithm with HTTP 401. Never treat public key bytes as an HMAC secret.
- Reject embedded key or remote key header injection parameters: `jwk`, `jku`, `x5u`, `x5c`, `x5t`, and `x5t#S256`. Never fetch URLs from JWS headers.
- Reject any JWS carrying a `crit` header (no critical extensions are supported).
- Verify genuine RFC 8032 Ed25519 signatures over `ASCII(header_b64 + "." + payload_b64)` with strict 64-byte signature length and canonical `S < L` check.

### 2. Strict `(issuer, kid)` Isolation and Claim Validation (`verifier.py`, `jwks_cache.py`)
- Require a non-empty string `kid` in the JWS header matching `^[A-Za-z0-9._:-]{1,128}$` and not containing `..`. Reject missing `kid`, whitespace, control characters, path traversal characters, or Unicode homoglyphs.
- Scope all cached keys strictly by `(issuer, kid)` so keys from one issuer can never verify or overwrite keys for another issuer even when both issuers reuse the same `kid`.
- Never fall back to the first key or any other key when `kid` is missing or unknown.
- Reject keys marked revoked (`status == "revoked"`) or expired (numeric JWK `exp <= now`).
- Validate payload claims:
  - `iss`: required string present in the configured allowlist `issuer_jwks_map`.
  - `aud`: required, must match `expected_audience` (exact string or list of strings containing `expected_audience`).
  - `receipt_id`: required non-empty string.
  - `exp`: required numeric timestamp; reject when `now - clock_skew_sec >= exp`.
  - `nbf`: if present, must be numeric; reject when `now + clock_skew_sec < nbf`.
  - `iat`: required numeric timestamp; reject when `iat > now + clock_skew_sec`.

### 3. Safe JWKS Key Rotation and Anti-Cache-Poisoning (`jwks_cache.py`)
- Fetch JWKS only from explicitly configured allowlisted `issuer -> jwks_url` entries. Never follow `jku` headers or synthesize `{iss}/.well-known/jwks.json` URLs.
- Validate upstream JWKS responses completely before updating the cache:
  - HTTP status must be 200 and body must be a JSON object with a non-empty `keys` list.
  - Reject responses with duplicate `kid` values within the same issuer JWKS.
  - Accept only valid OKP Ed25519 signing keys (`kty == "OKP"`, `crv == "Ed25519"`, `use` absent or `"sig"`, `alg` absent or `"EdDSA"`, valid `kid`, and canonical base64url `x` decoding to a valid 32-byte Ed25519 curve point).
  - If the upstream response fails HTTP 200, contains malformed JSON, has an empty `keys` list, has duplicate `kid` entries, or has zero valid Ed25519 keys, preserve the last-known-good cache for that issuer instead of wiping it, increment `jwks_refresh_errors`, and reject the unknown `kid`.
- Perform atomic per-issuer cache swap on valid refresh so removed keys from a rotated JWKS are immediately evicted.
- Trigger a bounded single-flight refresh on cache-miss `kid` for an allowlisted issuer, enforcing `refresh_cooldown_sec` between refresh attempts per issuer so unknown-`kid` floods cannot stampede upstream while legitimate rotations succeed immediately.
- Refresh when `cache_ttl_sec` expires so key revocations are picked up automatically even without a new `kid`.

### 4. Metrics Isolation (`metrics.py`)
- Exclude requests carrying header `X-Pilot-QA: 1` (case-insensitive header name, trimmed value `"1"`) from external `/api/metrics` counters (`requests_total`, `verify_ok`, `verify_failed`) while still processing those requests normally.

## Constraints
- Keep the package Python 3.12 stdlib only (no third-party packages required at runtime).
- Preserve `/healthz`, `/api/metrics`, `/api/verify-receipt`, and existing smoke tests.

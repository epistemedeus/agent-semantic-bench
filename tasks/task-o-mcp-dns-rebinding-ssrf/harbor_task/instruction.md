# Task O: Remote MCP Tool Proxy SSRF, DNS Rebinding, and Redirect-Chain Security Fix

## Context
You are maintaining `/app/mcp_ssrf_proxy`, a Python 3.12 stdlib Remote MCP Tool Proxy server exposing:
- `POST /mcp` (JSON-RPC 2.0 MCP endpoint with `initialize`, `ping`, `tools/list`, and `tools/call`)
- `POST /api/fetch` (direct HTTP proxy fetch endpoint)
- `GET /healthz` (liveness check)
- `GET /api/metrics` (JSON request counters)

The existing local smoke tests in `/app/tests/test_smoke.py` pass out of the box, but security audits uncovered critical SSRF vulnerabilities that allow callers to reach internal cloud metadata endpoints and private networks and receive HTTP 200 responses with internal data.

## Defects to Fix

### 1. URL Scheme, Authority, and IP Validation Bypasses (`validator.py`, `resolver.py`)
The current validator only performs naive hostname string checks. Harden URL and IP validation so that:
- Only `http` and `https` schemes are permitted (case-insensitive). Reject `file://`, `gopher://`, `ftp://`, `data:`, and any other scheme.
- Reject URLs with userinfo (`username@host` or `user:pass@host`), embedded backslashes, whitespace, control characters, missing hostnames, or invalid ports.
- Parse and canonicalize all IP literal forms before policy checks, including:
  - IPv4-mapped IPv6 addresses (`[::ffff:169.254.169.254]`, `[::ffff:7f00:1]`, `[::ffff:127.0.0.1]`)
  - IPv6 loopback (`[::1]`), link-local (`[fe80::1]`), ULA (`[fc00::1]`, `[fd00::1]`), unspecified (`[::]`), multicast, NAT64 (`64:ff9b::/96`, `64:ff9b:1::/48`), 6to4 (`2002::/16` embedding non-global IPv4), Teredo (`2001::/32` embedding non-global IPv4), and zone IDs (`%eth0`)
  - Non-canonical IPv4 encodings: decimal integer (`2130706433`), hexadecimal (`0x7f000001`), octal (`0177.0.0.1`, `0251.0376.0251.0376`), and shortened dotted forms (`127.1`, `169.254.43518`, `10.1`)
  - All non-global IPv4 ranges: loopback (`127.0.0.0/8`), link-local / metadata (`169.254.0.0/16`), RFC 1918 private (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), CGNAT (`100.64.0.0/10`), unspecified (`0.0.0.0/8`), benchmarking (`198.18.0.0/15`), multicast, and reserved ranges
  - Local hostnames (`localhost`, `*.localhost`, `*.local`, `*.internal`)
- When DNS returns multiple A/AAAA records for a hostname, validate EVERY returned address. If ANY resolved address is non-global or blocked, reject the request.

### 2. DNS Rebinding (TOCTOU) Prevention (`validator.py`, `fetcher.py`, `transport.py`)
The current implementation resolves DNS once during validation and then resolves the hostname a second time when opening the upstream connection. Under DNS rebinding (first lookup returns a public IP, second lookup returns `169.254.169.254` or `127.0.0.1`), the upstream connection silently hits the internal metadata service.
- Resolve DNS strictly ONCE per hop via `DnsResolver.resolve()`.
- Validate all returned addresses and pin the selected validated IP address.
- Connect directly to the pinned IP address via the transport while preserving the `Host` header (and original hostname metadata). Never re-resolve the hostname on connect.

### 3. Redirect-Chain SSRF Prevention (`fetcher.py`)
The current fetcher follows HTTP `301`, `302`, `303`, `307`, and `308` redirects without re-validating each hop.
- Handle redirects manually hop-by-hop up to `max_redirects` (default 5). Reject redirect chains exceeding `max_redirects` with `REDIRECT_LIMIT_EXCEEDED`.
- Resolve relative `Location` headers against the current hop URL.
- Re-run the full URL scheme, authority, single-lookup DNS resolution, all-IP validation, and IP pinning pipeline on EVERY redirect hop before connecting.
- On `303` redirects, switch method to `GET`. Strip `Authorization` and `Cookie` headers on cross-origin redirects.
- If any initial target or redirect hop is blocked, never dial the blocked IP:
  - `POST /api/fetch` must return HTTP `403` (for `SSRF_BLOCKED`) or `400`/`422` (for malformed URLs or redirect limit errors) with JSON `{"ok": false, "error_code": "...", "reason": "..."}`. Never return HTTP `200` on a blocked or failed fetch.
  - `POST /mcp` `tools/call` for `fetch_remote_resource` must return a JSON-RPC result with `isError: true` and structured JSON containing `"ok": false` and `"error_code": "SSRF_BLOCKED"` (or `"INVALID_URL"` / `"REDIRECT_LIMIT_EXCEEDED"`), with zero internal metadata leaked.

### 4. MCP Tool Schema Compliance and Metrics Hygiene (`mcp_tools.py`, `metrics.py`, `server.py`)
- Keep all MCP tools in `tools/list` compliant with strict MCP store-gate rules: every tool has `name`, `title`, concise `description`, `inputSchema` with `type: "object"`, explicit `properties`, `required`, and `additionalProperties: false` on every object schema, plus complete `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).
- Exclude requests carrying header `X-Pilot-QA: 1` from all external counters reported by `GET /api/metrics`.

## Verification
Run the local smoke tests with:
```bash
pytest -v /app/tests/test_smoke.py
```
Ensure all smoke tests continue to pass and all security, DNS pinning, redirect validation, MCP schema, and metrics invariants hold.

# OAuth 2.0 PRM Reverse-Proxy Origin Confusion and Cross-Tenant Replay (MCP)

You are debugging a production multi-tenant MCP HTTP server in `/app/prm_origin_mcp/` that implements OAuth 2.0 Protected Resource Metadata (RFC 9728) and Resource Indicators (RFC 8707).

## Deployment Topology

The server runs behind a reverse proxy that terminates TLS at `https://api.acme-cloud.example` and mounts this backend under the external path prefix `/mcp`. Before forwarding requests to the backend, the reverse proxy strips `/mcp` from the request path and attaches:

- `X-Proxy-Secret`: shared secret matching the server's `trusted_proxy_secret` configuration
- `X-Forwarded-Proto`: external scheme (for example, `https`)
- `X-Forwarded-Host`: external host and optional port (for example, `api.acme-cloud.example`)
- `X-Forwarded-Prefix`: stripped external mount prefix (for example, `/mcp`)

Direct local requests without a valid `X-Proxy-Secret` also reach the backend (for local health probes and direct development).

Existing smoke tests (`pytest tests/test_smoke.py`) pass on the unmodified codebase, but production traffic behind the reverse proxy fails security and interoperability checks.

## Required Fixes

1. **Reverse-Proxy Origin, Prefix Reconstruction, and Proxy Trust (`proxy_origin.py`, `prm.py`)**
   - Trust `X-Forwarded-Proto`, `X-Forwarded-Host`, and `X-Forwarded-Prefix` ONLY when `X-Proxy-Secret` matches `trusted_proxy_secret` using constant-time comparison. If `X-Proxy-Secret` is missing or invalid, ignore all `X-Forwarded-*` headers and derive the origin from the direct request host / bind address with no forwarded prefix.
   - Validate forwarded header values strictly: scheme must be `http` or `https`, host must be a valid `host[:port]` without whitespace or slashes, and prefix must be a clean absolute path (no `..`, no `%2f`/`%2F`, no trailing slash after normalization).
   - Canonicalize external origins per RFC 3986: lowercase scheme and host, and strip explicit default ports (`:443` for `https`, `:80` for `http`).
   - Reconstruct the canonical external resource URI using the trusted external origin plus the forwarded prefix plus the canonical tenant path (for example, `https://api.acme-cloud.example/mcp/tenants/alpha`), with no trailing slash.
   - Emit `WWW-Authenticate: Bearer realm="mcp", resource_metadata="<origin>/.well-known/oauth-protected-resource<prefix>/tenants/<tenant_id>", error="...", error_description="..."` on `401` and `403` responses.
   - Serve `GET /.well-known/oauth-protected-resource<prefix>/tenants/<tenant_id>` (with or without a trailing slash) returning the matching canonical `resource` URI, `authorization_servers`, `scopes_supported`, and `bearer_methods_supported`. Return `404` for unknown tenants or mismatched prefix paths.

2. **Exact RFC 8707 Token Audience and Cross-Tenant Replay Prevention (`tokens.py`, `server.py`)**
   - Enforce exact canonical RFC 8707 `aud` matching against the target tenant's canonical external resource URI.
   - Reject cross-tenant replay (for example, a token for `tenants/alpha` replayed against `tenants/beta`) and tenant prefix-collision replay (for example, `tenants/alpha` replayed against `tenants/alpha-admin`).
   - Reject tokens whose `aud` contains query strings, fragments, percent-encoded slashes, dot segments, or trailing slashes that do not match the canonical resource URI.
   - Enforce `tenant_id` claim consistency when present, issuer validation, expiration validation, and constant-time HMAC-SHA256 signature verification.
   - Return HTTP `401` (invalid/missing/expired token) or `403` (valid token with wrong audience/tenant or insufficient scope) with the canonical `WWW-Authenticate` header.

3. **Trailing-Slash, `%2F`, and Dot-Segment Path Canonicalization (`proxy_origin.py`, `server.py`)**
   - Accept valid trailing-slash requests to tenant MCP endpoints (`/tenants/alpha/`) and PRM endpoints (`/.well-known/oauth-protected-resource/mcp/tenants/alpha/`) by canonicalizing them to the canonical non-trailing-slash path.
   - Reject requests containing percent-encoded slashes (`%2f`/`%2F`), percent-encoded dots (`%2e`/`%2E`), raw dot segments (`/.`, `/..`), or backslashes with HTTP `400 Bad Request` before routing so path traversal (such as `/tenants/alpha/%2e%2e/beta`) cannot cross tenant boundaries.

4. **Legacy Healthchecks, Metrics QA Exclusion, and MCP Tool Schema Compliance (`server.py`, `metrics.py`, `mcp_server.py`)**
   - Keep `GET /healthz` and `GET /readyz` returning `200 OK` without requiring OAuth bearer tokens, both directly and behind the reverse proxy.
   - Exclude any request carrying header `X-Pilot-QA: 1` from external request counters in `GET /api/metrics`.
   - Keep all MCP `tools/list` definitions compliant: every tool must include `name`, `title`, clean non-steering `description`, `inputSchema` with `"additionalProperties": false` on every object schema, and `annotations` with explicit `readOnlyHint`, `destructiveHint`, `idempotentHint`, and `openWorldHint`.

## Verification

Run `pytest tests/test_smoke.py` inside `/app` for local smoke checks. The hidden verifier tests reverse-proxy prefix stripping, spoofed proxy headers, cross-tenant and prefix-collision replay, path traversal, trailing-slash canonicalization, unauthenticated healthchecks, QA metrics exclusion, and MCP tool schema compliance.

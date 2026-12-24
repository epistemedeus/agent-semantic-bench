# OAuth 2.1 MCP Authorization Server: PKCE S256 Downgrade and RFC 8707 Resource Binding

You are debugging a production OAuth 2.1 authorization server and protected MCP resource server in `/app/oauth_pkce_mcp/`.

## Topology

- Authorization server issuer: `https://auth.example` with `GET /oauth/authorize`, `POST /oauth/token` (form or JSON body), and `GET /.well-known/oauth-authorization-server`. `/oauth/authorize` answers a valid request with `302` and a `Location` redirect carrying `code`.
- Registered public clients: `mcp-client-a` (redirect `https://client.example/callback`) and `mcp-client-b` (redirect `https://client-b.example/oauth/cb`).
- Protected MCP endpoints: `POST /mcp/tenant-a` for canonical resource `https://mcp-a.example/mcp` and `POST /mcp/tenant-b` for canonical resource `https://mcp-b.example/mcp`.
- RFC 9728 metadata: `GET /.well-known/oauth-protected-resource/mcp/tenant-a` and `GET /.well-known/oauth-protected-resource/mcp/tenant-b`.
- Operations: `GET /healthz` and `GET /api/metrics`.

The CLI `python3 -m oauth_pkce_mcp` accepts `--host`, `--port` (0 binds an ephemeral port), `--issuer`, `--signing-secret`, `--code-ttl`, and `--token-ttl`, and prints `LISTENING http://<host>:<port>` once bound.

Existing smoke tests (`pytest tests/test_smoke.py`) pass on the unmodified codebase, but adversarial clients can downgrade PKCE and replay tokens across resources.

## Required Fixes

1. **Mandatory PKCE S256 (`pkce.py`, `oauth.py`)**
   - Advertise `code_challenge_methods_supported: ["S256"]` in the authorization server metadata.
   - Reject `/oauth/authorize` requests with `400 invalid_request` when `code_challenge` is missing, when `code_challenge_method` is missing or anything other than exactly `S256` (including `plain`), and when the challenge is not 43 characters of unpadded base64url.
   - On `/oauth/token`, require a `code_verifier` of 43 to 128 characters from `[A-Za-z0-9-._~]` and compare `BASE64URL(SHA256(ASCII(code_verifier)))` with the stored challenge using `hmac.compare_digest`.
   - Make authorization codes single use: consume the code on its first presentation, including presentations that later fail PKCE, client, redirect, or resource checks. Bind each code to the exact `client_id` and exact `redirect_uri` from the authorization request, and reject expired codes (`--code-ttl`) with `400 invalid_grant`.

2. **RFC 8707 resource binding (`oauth.py`, `tokens.py`)**
   - Require a `resource` indicator on both `/oauth/authorize` and `/oauth/token`: an absolute `https://` URI without fragment, query, userinfo, percent-encoded path octets, or dot segments. Canonicalize scheme and host to lowercase, drop the default `:443` port, and require an exact match against the allowlist `https://mcp-a.example/mcp`, `https://mcp-b.example/mcp`. Invalid or missing resources return `400 invalid_target`.
   - If `resource` on `/oauth/token` does not equal the resource bound to the authorization code, return `400 invalid_target`.
   - Set `aud` in the issued access token to the exact validated resource URI.
   - On `POST /mcp/tenant-a` and `POST /mcp/tenant-b`, verify signature, issuer, expiry, required scope, and exact `aud` equal to that endpoint's canonical resource. Cross-resource replay, wildcard, missing, or otherwise non-exact audiences return `401` with `WWW-Authenticate: Bearer realm="mcp", resource_metadata="<resource origin>/.well-known/oauth-protected-resource/mcp/<tenant>", error="invalid_token"`. Insufficient scope returns `403`.

3. **Operations and MCP tool schemas (`server.py`, `metrics.py`, `mcp_server.py`)**
   - Keep `GET /healthz` returning `200` without authentication.
   - Exclude requests carrying `X-Pilot-QA: 1` from the external counters returned by `GET /api/metrics`.
   - Keep every `tools/list` tool compliant: `name`, `title`, concise non-steering `description`, `inputSchema` of `type: "object"` with explicit `properties`, `required`, and `additionalProperties: false` on every object schema, and `annotations` with boolean `readOnlyHint`, `destructiveHint`, `idempotentHint`, and `openWorldHint`.

## Verification

Run `pytest tests/test_smoke.py` inside `/app` for local smoke checks. The hidden verifier exercises PKCE downgrade variants, verifier syntax, code replay and burning, client and redirect binding, code expiry, resource canonicalization and mismatch, token audience binding, cross-resource MCP replay, forged audiences, scope checks, QA metrics exclusion, and tool schema compliance.

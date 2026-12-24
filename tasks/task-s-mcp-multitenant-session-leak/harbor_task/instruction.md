# Task S: Multi-Tenant Streamable HTTP MCP Server - SSE Resumption, Session Isolation, and OAuth 2.1 PRM

You are given a 12-file Python stdlib `asyncio` multi-tenant Streamable HTTP MCP server in `/app/mcp_multitenant_sse/`.
Single-tenant smoke tests in `/app/tests/test_smoke.py` currently pass, but the server has coupled cross-layer security and concurrency defects under multi-tenant production traffic.

## Required Fixes

1. **Tenant-Bound Sessions (`sessions.py`, `server.py`)**:
   - Bind every `Mcp-Session-Id` to `(tenant_id, sub, canonical_resource)`.
   - When an authenticated caller supplies an `Mcp-Session-Id` owned by another tenant, another subject, or another canonical resource, reject with HTTP `403` and JSON `{"error": "TENANT_SESSION_MISMATCH", ...}`. Never return HTTP `200`.
   - When an `Mcp-Session-Id` does not exist, reject with HTTP `404` and JSON `{"error": "SESSION_NOT_FOUND", ...}`.

2. **Partitioned SSE Event Log & `Last-Event-ID` Replay (`event_log.py`, `server.py`)**:
   - Partition event logs strictly by `(tenant_id, session_id)` with per-session sequence numbers and opaque, session-bound authenticated event IDs (never raw global integers).
   - On `GET /mcp/{tenant_id}/stream` (or `GET /mcp/{tenant_id}`) with `Last-Event-ID`, replay ONLY events belonging to that exact `(tenant_id, session_id)` strictly after `Last-Event-ID`.
   - If `Last-Event-ID` is malformed, unknown, or belongs to another session or tenant, reject with HTTP `404` and generic JSON `{"error": "EVENT_ID_NOT_FOUND", ...}` without leaking whether another tenant's event exists.

3. **Async Concurrency Context Isolation (`tools.py`, `server.py`)**:
   - Eliminate all shared mutable per-request state on `ToolDispatcher` and `MultiTenantMCPServer` (`_current_tenant`, `_current_sub`, `_active_session_id`).
   - Pass immutable `RequestContext` explicitly (with `contextvars.ContextVar` isolation and per-tenant storage locks) so concurrent interleaved async calls from different tenants never contaminate each other's records or SSE event streams.

4. **OAuth 2.1 PRM (RFC 9728), Audience Binding (RFC 8707), and Strict Scope Enforcement (`scopes.py`, `auth.py`, `prm.py`, `tools.py`)**:
   - Parse scopes strictly using RFC 6749 ASCII `scope-token` syntax; reject any Unicode zero-width characters (`\u200b`, `\u200c`, `\u200d`, `\ufeff`, `\u2060`), control characters, or non-ASCII characters with HTTP `401`.
   - Match scopes by exact token set membership (never substring matching).
   - Verify JWT `alg == "HS256"`, signature, `exp`, `iss == config.issuer`, `claims["tenant_id"] == path_tenant_id`, and exact RFC 8707 `aud` match against `canonical_resource_uri(config.public_origin, path_tenant_id)` (no trailing-slash fuzzing or prefix matching).
   - Enforce per-tool required scopes before execution: `get_vault_record` / `list_vault_records` require `mcp:read`, `put_vault_record` requires `mcp:write`, `delete_vault_record` requires `mcp:admin`. Reject insufficient scopes with HTTP `403` and RFC 9728 `WWW-Authenticate: Bearer resource_metadata="...", error="insufficient_scope", scope="<required>"`.
   - Return RFC 9728 `WWW-Authenticate: Bearer resource_metadata="...", error="invalid_token", ...` on HTTP `401`.
   - Serve tenant-specific PRM metadata at `GET /.well-known/oauth-protected-resource/mcp/{tenant_id}` with exact `resource`, `authorization_servers`, `scopes_supported`, and `bearer_methods_supported`.

5. **Metrics & MCP Store-Gate Compliance (`metrics.py`, `tools.py`)**:
   - Exclude requests with header `X-Pilot-QA: 1` and `/api/metrics` self-reads from `external_requests_total` in `GET /api/metrics`.
   - Preserve strict MCP tool metadata compliance (`title`, clean `description`, `additionalProperties: false` on every object schema, and complete `annotations`).

## Verification

Run `pytest -q /app/tests/test_smoke.py` to verify baseline smoke behavior while developing your fix.

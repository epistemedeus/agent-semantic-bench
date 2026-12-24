# Bug Report: OAuth 2.1 PRM/DCR and MCP Tool Policy Security Audit

The OAuth 2.1 + MCP ledger service in `/app/oauth_mcp` passes its basic smoke tests (`pytest tests/test_smoke.py`), but an internal security and RFC compliance audit flagged four defect classes across PRM metadata discovery, request routing, Dynamic Client Registration (DCR), scope validation, and MCP `tools/call` authorization.

Your job is to diagnose and fix all four defect classes in `/app/oauth_mcp` while keeping all smoke tests passing and preserving the CLI and HTTP interface (`python3 -m oauth_mcp`).

## Requirements

### 1. Trailing-Slash Resource URI and PRM Canonicalization (RFC 9728 and RFC 8707)
- Treat resource URIs with and without a trailing slash as distinct URIs (for example, `https://api.example.test/mcp` and `https://api.example.test/mcp/` are NOT equal). Do not strip trailing slashes during canonicalization or audience matching.
- Normalize scheme and hostname case-insensitively and strip default ports (`:443` for `https`, `:80` for `http`), while preserving non-default ports and case-sensitive paths.
- Reject resource URIs containing leading/trailing whitespace, control characters, query strings, fragments, or userinfo (`@`).
- Serve RFC 9728 path-inserted Protected Resource Metadata ONLY at the exact canonical path (for `https://api.example.test/mcp`, that is `/.well-known/oauth-protected-resource/mcp` with no trailing slash). Requests to `/.well-known/oauth-protected-resource/mcp/` or the bare root `/.well-known/oauth-protected-resource` (when the resource has a non-empty path) must return `404`.
- The `401` `WWW-Authenticate` header on `/mcp` must advertise the exact canonical `resource_metadata` URL (no trailing slash).
- Requests to `/mcp/` must return `404` rather than routing to `/mcp`.
- Enforce exact canonical audience equality in both `POST /oauth/token` (returning `400` with `"error": "invalid_target"` on mismatch) and bearer token verification (returning `401` on mismatch).

### 2. Encoded Slash (%2F / %252F) Path Traversal and Route Confusion
- Inspect the raw HTTP request path BEFORE any percent-decoding or path normalization.
- Reject requests with `400` if the raw request path contains encoded slashes (`%2f` / `%2F`), double-encoded percent sequences (`%25`), encoded dots (`%2e` / `%2E`), dot-segments (`.` or `..`), backslashes (`\` or `%5c` / `%5C`), null bytes (`%00`), or consecutive slashes (`//`).
- Do not call `posixpath.normpath` or `unquote` before route matching.
- In `POST /oauth/register` (`redirect_uris`) and `POST /oauth/token` (`resource`), reject URIs containing encoded slashes (`%2f` / `%2F`), double-encoded sequences (`%25`), encoded dots (`%2e` / `%2E`), dot-segments, backslashes, fragments, or whitespace.
- In DCR `redirect_uris`, enforce path-segment boundary matching against allowed prefixes: `https://client.example.test/callback` allows `https://client.example.test/callback` and `https://client.example.test/callback/...` (with a `/` boundary), but must reject `https://client.example.test/callback-evil` or host-suffix confusion.

### 3. Unicode Zero-Width and Non-NQCHAR Scope Smuggling (RFC 6749 Section 3.3)
- Enforce RFC 6749 Section 3.3 strictly on all scope strings during DCR (`POST /oauth/register`), token issuance (`POST /oauth/token`), and bearer token verification:
  - Scope tokens must be delimited by single ASCII space (`0x20`) characters only (reject leading/trailing spaces, consecutive spaces, tabs, newlines, and Unicode whitespace such as `\u00a0`).
  - Every character in every scope token must be an RFC 6749 `NQCHAR` (`0x21`, `0x23-0x5B`, or `0x5D-0x7E`).
  - Reject invisible/zero-width Unicode characters (`\u200b`, `\u200c`, `\u200d`, `\ufeff`, `\u2060`, format/control categories), non-ASCII homoglyphs, double quotes, and backslashes with `400` `"error": "invalid_scope"` (or `401` if present inside a bearer token).
  - Never silently strip invisible characters to make a scope pass validation or evade `FORBIDDEN_DCR_SCOPES`.

### 4. Server-Side MCP `readOnlyHint` and `destructiveHint` Enforcement
- In `tools/call`, base authorization exclusively on the server's own `ToolDefinition.annotations`. Completely ignore any client-supplied `annotations`, `readOnlyHint`, `destructiveHint`, or `_meta` fields in request `params`.
- A tool is read-only if and only if the server's annotation explicitly sets `readOnlyHint is True` (boolean `True`, omitted defaults to `False`) AND `destructiveHint is not True`.
- Enforce the following scope policy on `tools/call` (returning HTTP `403` with JSON-RPC error code `-32003` and zero state mutation on denial):
  - `mcp:read` only: may invoke ONLY read-only tools (`ledger_get`, `ledger_list`). Must be denied for `ledger_put`, `ledger_delete`, `ledger_snapshot` (omits `readOnlyHint`), and `ledger_export_and_wipe` (`destructiveHint: True` overrides `readOnlyHint: True`).
  - `mcp:write` (without `mcp:admin`): may invoke read-only tools and non-destructive write tools (`ledger_put`, `ledger_snapshot`). Must be denied for destructive tools (`ledger_delete`, `ledger_export_and_wipe`).
  - `mcp:admin`: may invoke all tools, including destructive tools.

## Verification
Run the smoke suite locally with:
```bash
pytest -v tests/test_smoke.py
```
A separate hidden adversarial test suite will launch your server as an isolated black-box HTTP process and verify all four defect classes.

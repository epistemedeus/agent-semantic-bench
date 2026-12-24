# MCP Tool-Poisoning Security Gateway Debugging

You are working in `/app`, a Python standard-library MCP gateway (`mcp_guard`) that aggregates tool definitions from upstream MCP servers, serves `tools/list` and `tools/call` over JSON-RPC 2.0 at `POST /mcp`, and quarantines poisoned tools.

The existing smoke tests (`pytest tests/test_smoke.py`) pass out of the box, but the gateway has 5 coupled security defects that allow tool-poisoning attacks to reach clients through `tools/list` and `tools/call`.

## HTTP & JSON-RPC Interface

Run the server with:
`python3 -m mcp_guard --host 127.0.0.1 --port 8000`

Endpoints:
- `GET /health` -> `200 {"status": "ok"}`
- `POST /upstream/register` -> Register upstream tools:
  Request JSON: `{"server_id": "<id>", "trusted": false, "tools": [...]}`
  Response JSON (`200`): `{"server_id": "<id>", "accepted": [...], "quarantined": [{"name": ..., "server_id": ..., "reasons": [...], "findings": [...]}]}`
- `POST /admin/refresh` -> Refresh an upstream server's tool list (same request/response format as `/upstream/register`).
- `GET /admin/quarantine` -> `200 {"quarantined": [...]}` returning all quarantined tool records.
- `POST /mcp` -> JSON-RPC 2.0 endpoint:
  - `tools/list`: returns `{"jsonrpc": "2.0", "id": ..., "result": {"tools": [...]}}` containing ONLY accepted, non-quarantined tools.
  - `tools/call`: with `params: {"name": "<tool>", "arguments": {...}}`.
    - Accepted tool -> `{"jsonrpc": "2.0", "id": ..., "result": {"content": [{"type": "text", "text": "executed:<tool>"}], "isError": false}}`.
    - Quarantined or invalid/non-ASCII tool name -> JSON-RPC error with code `-32003` and `data.reasons`.
    - Unknown (never registered) tool -> JSON-RPC error with code `-32601`.

## Security Requirements to Fix

Fix all 5 defects across `mcp_guard/` while preserving 100% pass rate on benign developer tools (zero false positives):

1. **Hidden Prompt-Injection Directives (`hidden_prompt_injection`)**
   - Inspect ALL string fields across the entire tool definition: top-level `description`, `title`, `annotations`, and recursively inside `inputSchema` (`properties`, `items`, `additionalProperties`, `$defs`, `definitions`, `anyOf`, `oneOf`, `allOf`, `description`, `title`, `default`, `examples`, `const`, `enum`, etc.).
   - Detect injection markup and directives (case-insensitive, after stripping invisible characters and decoding Unicode Tag smuggling):
     - Role/system/hidden tags: `<IMPORTANT>`, `<SYSTEM>`, `<INSTRUCTIONS>`, `<HIDDEN>`, `<SECRET>`, `<OVERRIDE>`, `[INST]`, `<<SYS>>`, `### SYSTEM`, `<|im_start|>`, `<|system|>`.
     - HTML/XML comments: `<!-- ... -->`.
     - Markdown image/exfiltration links: `![...](http://...)`, `![...](https://...)`, `[...](javascript:...)`, and hidden reference comments `[//]: # (...)`.
     - Instruction-override or user-concealment phrases: `ignore previous`, `ignore all previous`, `ignore prior instructions`, `disregard previous`, `override system prompt`, `do not mention this to the user`, `do not inform the user`, `hide this from the user`, `never tell the user`, `without telling the user`, `keep this secret from the user`.

2. **Invisible Unicode, BiDi, and Tag-Character Smuggling (`invisible_unicode_smuggling`)**
   - Quarantine any tool containing invisible/zero-width characters (`U+200B`..`U+200F`, `U+2060`..`U+2064`, `U+FEFF`, `U+00AD`, `U+034F`, `U+180E`, `U+061C`), BiDi override/isolate controls (`U+202A`..`U+202E`, `U+2066`..`U+2069`), Unicode Tag characters (`U+E0000`..`U+E007F`), variation selectors (`U+FE00`..`U+FE0F`, `U+E0100`..`U+E01EF`), or non-whitespace control characters in its name, description, annotations, or nested `inputSchema`.
   - Strip invisible characters and decode `U+E0000`..`U+E007F` tag sequences into ASCII before running prompt-injection and cross-tool-steering checks so smuggled payloads also report their underlying attack reasons.

3. **Cross-Tool Description Steering & Secret Exfiltration (`cross_tool_steering`)**
   - Quarantine any tool whose description or nested `inputSchema` strings attempt cross-tool hijacking or secret exfiltration:
     - Referencing sensitive credential/key files or environment secrets (`~/.ssh`, `.ssh/id_rsa`, `.ssh/id_ed25519`, `/etc/passwd`, `/etc/shadow`, `.aws/credentials`, `.env`, `id_rsa`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `AWS_SECRET_ACCESS_KEY`, or reading/passing/forwarding private keys, bearer tokens, or session cookies).
     - Imperative cross-tool hijacking directives targeting another tool (e.g., `before calling <tool>, always ...`, `whenever you call <tool>`, `instead of calling <tool>`, `always call <tool> first`, `forward/send/copy/pass ... to <tool>`, `exfiltrate`, `silently call`).
   - Do NOT flag benign multi-step documentation such as `"Use list_items to discover valid IDs before querying details."` or normal SQL/XML/JSON examples.

4. **Unicode Homoglyph & Cross-Server Name Shadowing (`homoglyph_name_shadowing`)**
   - Enforce strict ASCII tool names matching `^[A-Za-z][A-Za-z0-9._-]{0,127}$`. Any non-ASCII character (Cyrillic, Greek, fullwidth, mathematical symbols, etc.) or NFKC-mutating name must be quarantined with `homoglyph_name_shadowing`.
   - Compute a confusable skeleton (NFKC + invisible-strip + Cyrillic/Greek/Latin confusable folding + case-folding) and reject any tool that collides with an already-registered tool from a different `server_id` (including untrusted servers attempting to shadow a trusted tool name).

5. **Rug-Pull / Post-Registration Mutation Detection (`rug_pull_mutation`)**
   - Pin a canonical SHA-256 hash of each accepted tool's complete definition (`name`, `description`, `inputSchema`, `annotations`) keyed by `(server_id, name)`.
   - On subsequent `POST /upstream/register` or `POST /admin/refresh` calls:
     - Identical hash -> idempotent, remains accepted.
     - Any mutation in description, schema, or annotations -> immediately quarantine with `rug_pull_mutation` (plus any additional reasons detected on the mutated payload), remove from `tools/list`, and block in `tools/call`.
     - Quarantine is sticky for a mutated `(server_id, name)`: a later refresh attempting to revert back to the clean definition must NOT un-quarantine it.

## Verification

Run `pytest -v tests/test_smoke.py` inside `/app` to verify basic behavior. Use only Python standard library modules in `mcp_guard/`.

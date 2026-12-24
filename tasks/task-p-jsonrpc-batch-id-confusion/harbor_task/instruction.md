# Fix Async Streamable HTTP MCP JSON-RPC 2.0 Batch ID Confusion

You are debugging a pure Python stdlib `asyncio` Streamable HTTP MCP server under `/app/mcp_batch_server/`.
Local smoke tests (`pytest tests/test_smoke.py`) pass out of the box, but production traffic exhibits silent HTTP 200 response-ID swaps under concurrent batch execution and multiple JSON-RPC 2.0 protocol violations.

## Observed Defects to Fix

1. **Out-of-Order Async Batch ID Confusion and Shared Mutable State (`batch.py`)**
   - Concurrent batch requests with different tool latencies currently map faster tool results onto slower callers' JSON-RPC `id` values while returning HTTP `200 OK`.
   - Concurrent HTTP `POST /mcp` requests also cross-contaminate response `id` values through shared mutable state on `BatchDispatcher`.
   - Requirement: bind each JSON-RPC response `id` strictly and immutably to its own originating request object across `await` boundaries, with zero shared mutable per-request state across concurrent batch items or concurrent HTTP requests, while preserving true concurrent async execution for batch items.

2. **JSON-RPC 2.0 ID Semantics and Type Preservation (`protocol.py`, `batch.py`)**
   - Detect notifications strictly by `"id" not in item` (never by Python truthiness).
   - Preserve exact JSON `id` values and types: `id: 0`, `id: ""`, `id: null`, integer `1`, and string `"1"` are all distinct valid non-notification requests and must never be dropped, coerced, or collided.
   - Reject invalid `id` types (booleans `true`/`false`, objects, arrays, non-finite numbers) with JSON-RPC `-32600` Invalid Request (`id: null`).

3. **JSON-RPC 2.0 Batch Protocol Edge Cases (`batch.py`, `protocol.py`, `server.py`)**
   - Notifications inside a batch (valid request objects omitting `"id"`) must still execute their side effects (such as `notifications/audit`) and must NOT emit any entry in the batch response array.
   - A batch containing only notifications must return HTTP `202 Accepted` with an empty body (never HTTP `200` with `[]` or null-id responses).
   - An empty batch `[]` must return HTTP `400 Bad Request` with a single JSON-RPC `-32600` Invalid Request error object (`{"jsonrpc": "2.0", "id": null, "error": {"code": -32600, ...}}`).
   - Mixed valid and invalid elements in a batch (non-object elements like `123`, `null`, `"bad"`, `[]`, missing/wrong `jsonrpc` version, non-string `method`, unknown method `-32601`, invalid tool params `-32602`) must each produce the exact matching error or result object without crashing, dropping, or shifting sibling items.

4. **Streamable HTTP SSE Framing (`sse.py`, `server.py`)**
   - When `POST /mcp` includes `Accept: text/event-stream`, return `Content-Type: text/event-stream; charset=utf-8` and `Cache-Control: no-cache`, emitting properly framed SSE events (`id: <seq>\nevent: message\ndata: <json>\n\n`), one frame per non-notification JSON-RPC response with exact `id` correlation.
   - Notification-only batches still return HTTP `202 Accepted` with an empty body even when `Accept: text/event-stream` is sent.

5. **MCP Tool Metadata and QA Metrics Isolation (`tools.py`, `metrics.py`)**
   - Preserve strict MCP tool metadata on `tools/list` (every tool has `name`, `title`, concise `description`, `inputSchema` with `additionalProperties: false` on every object schema, and complete `annotations`).
   - `GET /api/metrics` must exclude all requests carrying header `X-Pilot-QA: 1` (case-insensitive header name, trimmed value `"1"`) from every counter.

## Verification

- Existing smoke tests in `/app/tests/test_smoke.py` must continue to pass.
- Do not add third-party dependencies; keep the server pure Python 3.11+ stdlib.

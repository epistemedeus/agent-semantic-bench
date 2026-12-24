# Fix Streamable HTTP / SSE Frame Truncation and Stale Tool Cache in `sse_mcp_server`

You are given a Python stdlib Streamable HTTP and Server-Sent Events (SSE) MCP server in `/app/sse_mcp_server/`.
The local smoke suite (`pytest tests/test_smoke.py`) passes out of the box, but production traffic behind chunked proxies and reconnecting SSE clients triggers silent data corruption and stale HTTP 200 responses.

## Observed Production Defects

1. **Chunked Transfer and Partial JSON-RPC Frame Truncation (`sse_mcp_server/chunked.py`, `sse_mcp_server/server.py`)**
   - `POST /mcp` with `Transfer-Encoding: chunked` fails when a JSON-RPC request or batch is split across multiple chunks, including chunks split mid-JSON-key or mid-UTF-8 multibyte sequence.
   - Truncated chunked streams (premature EOF before the `0\r\n\r\n` terminator, malformed hex chunk sizes, missing CRLF chunk terminators), truncated `Content-Length` bodies, invalid UTF-8 bytes, and truncated JSON payloads currently return HTTP `200` (either with an empty result or a stale cached tool result).
   - Required behavior:
     - Reassemble arbitrary multi-chunk HTTP/1.1 `Transfer-Encoding: chunked` bodies strictly per RFC 9112 (supporting chunk extensions and trailing headers) and decode UTF-8 only after complete byte reassembly.
     - Enforce exact byte reads for `Content-Length` bodies.
     - Reject any genuinely truncated, malformed, or invalid-UTF-8 request body with HTTP `400` and JSON-RPC error code `-32700` (Parse Error). Never return HTTP `200` on a truncated or malformed frame.

2. **SSE Framing and `Last-Event-ID` Replay (`sse_mcp_server/sse.py`, `sse_mcp_server/server.py`)**
   - Multi-line SSE payloads are emitted without per-line `data:` prefixes, and `parse_sse_stream` drops multi-line continuations and silently accepts unterminated trailing frames.
   - `GET /mcp/stream` leaks events across different `Mcp-Session-Id` sessions, duplicates the last received event when resuming with `Last-Event-ID`, and silently ignores invalid non-integer `Last-Event-ID` values.
   - Required behavior:
     - Format multi-line payloads with one `data:` line per line and a blank-line terminator (`\n\n`).
     - Parse SSE streams cleanly across `\r\n` and `\n`, joining multi-line `data:` fields with `\n`, and raise `SSEFramingError` on an unterminated trailing frame.
     - Scope event logs and monotonic event IDs per `Mcp-Session-Id`. Replay strictly events with `event_id > last_event_id` without duplicates or drops. Return HTTP `400` when `Last-Event-ID` is malformed (non-integer or negative).

3. **Stale Cached Tool Results and Cache Key Isolation (`sse_mcp_server/cache.py`, `sse_mcp_server/server.py`)**
   - `ToolResultCache` keys entries only by `tool_name`, causing cross-session and cross-argument data leakage, caches mutating tools, never invalidates after writes, and serves stale cached responses with HTTP `200` when parse errors or backend errors occur.
   - Required behavior:
     - Key cache entries by `(session_id, tool_name, canonical_arguments_json, state_epoch)`.
     - Only cache tools whose metadata declares `annotations.readOnlyHint == True`. Never cache mutating tools.
     - Invalidate session cache entries immediately whenever a mutating tool executes (and bump `state_epoch`).
     - Never return stale cached data on parse errors, truncated frames, or backend failures (`BackendTransientError` must return HTTP `503` with JSON-RPC error code `-32603`).

4. **Metrics Exclusion and Healthchecks (`sse_mcp_server/metrics.py`, `sse_mcp_server/server.py`)**
   - Keep `GET /healthz` returning HTTP `200` `{"status": "ok"}`.
   - Requests carrying header `X-Pilot-QA: 1` (case-insensitive header name) MUST be excluded from `/api/metrics` external counters (`total_external_requests`, `mcp_requests`, `sse_replays`, `parse_errors`).
   - Preserve full MCP tool schema compliance in `tools/list` (every tool includes `name`, `title`, `description`, `inputSchema` with `additionalProperties: false` on every object schema, and all four `annotations` hints).

## Verification

Run `pytest -v tests/test_smoke.py` inside `/app` for basic smoke checks. Your changes will be evaluated against an isolated black-box test suite exercising raw TCP chunked framing, split UTF-8 sequences, truncated frames, SSE `Last-Event-ID` replay, cross-session cache isolation, write invalidation, backend failure handling, and QA metrics exclusion.

# Task L: Streamable HTTP / SSE MCP Server Frame Truncation and Stale Cache

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` debugging benchmark task targeting HUD DataVendor Rank #1 (Coding / Debugging).

## Task Summary

- **Task ID**: `epistemedeus/mcp-sse-stream-truncation`
- **Category**: `protocol-debugging`
- **Difficulty**: `hard`
- **Runtime**: Python 3.11+ stdlib only (no external server dependencies)

## Defect Surface

1. **HTTP/1.1 Chunked Transfer and Frame Truncation**: Naive chunked reading drops trailing chunks, corrupts multi-byte UTF-8 sequences split across chunk boundaries, and silently returns HTTP `200` on truncated chunked or `Content-Length` payloads instead of HTTP `400` with JSON-RPC `-32700`.
2. **SSE Framing and `Last-Event-ID` Replay**: Multi-line payloads break SSE `data:` framing, unterminated trailing frames are silently accepted, `EventLog` leaks events across `Mcp-Session-Id` sessions, and `Last-Event-ID` duplicates the last received event or ignores malformed IDs.
3. **Stale Tool Result Cache**: Cache keys only by `tool_name` (ignoring session, arguments, and `state_epoch`), caches mutating tools, skips write invalidation, and falls back to serving stale HTTP `200` responses on parse errors and backend failures.
4. **Metrics Exclusion and MCP Store-Gate Compliance**: Requests with `X-Pilot-QA: 1` must be excluded from `/api/metrics` external counters while preserving `/healthz` and strict `tools/list` schema compliance (`additionalProperties: false`, complete tool annotations).

## Local Verification Commands

```bash
# Smoke tests on unmodified starter
cd harbor_task/environment/app
/workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3 -m pytest -v tests/test_smoke.py

# Isolated Harbor 1.4 verifier against a candidate workspace
APP_DIR=/path/to/app VERIFIER_LOG_DIR=/tmp/task-l-logs \
  VERIFIER_PYTHON=/workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3 \
  bash harbor_task/tests/test.sh

# verifiers_env end-to-end tests (no-op 0.0, tamper/symlink 0.0, oracle 1.0)
PYTHONPATH=verifiers_env/src \
  /workspace/plan39-20261224/06-datavendor-tasks/task-a-oauth-mcp-debug/.venv/bin/python3 \
  -m pytest -v verifiers_env/tests/test_env.py
```

# Task P: Async Streamable HTTP MCP JSON-RPC 2.0 Batch ID Confusion

Harbor 1.4 (`schema_version = "1.4"`) and `verifiers` debugging benchmark targeting HUD DataVendor Rank #1 (Coding and Protocol Debugging).

## Overview

`mcp_batch_server` is a pure Python stdlib `asyncio` Streamable HTTP MCP server exposing `POST /mcp`, `GET /healthz`, and `GET /api/metrics`.
Local unit smoke tests pass on the unmodified starter repository, while the hidden isolated verifier checks adversarial concurrency, JSON-RPC 2.0 batch semantics, SSE framing, MCP tool metadata, and QA metrics exclusion invariants.

## Defect Surface

1. Out-of-order `asyncio.as_completed()` completion-order zipping onto input-order JSON-RPC `id` values.
2. Shared mutable `_active_request_id` overwritten across `await` boundaries by concurrent batch items and concurrent HTTP requests.
3. Python falsy `id` trap misclassifying `id: 0` and `id: ""` as notifications, plus missing rejection of invalid `id` types (booleans, objects, arrays).
4. Notification response emission inside mixed batches and HTTP 200 on notification-only batches instead of HTTP 202 Accepted with an empty body.
5. Empty batch `[]` returning HTTP 200 `[]` instead of HTTP 400 with JSON-RPC `-32600`, and non-object batch elements aborting sibling items.
6. Streamable HTTP `Accept: text/event-stream` missing `event: message` framing and swapping IDs.
7. `X-Pilot-QA: 1` requests polluting `/api/metrics` external counters.

## Layout

- `harbor_task/task.toml`: Harbor 1.4 manifest
- `harbor_task/instruction.md`: Task prompt
- `harbor_task/environment/Dockerfile`: Container environment
- `harbor_task/environment/app/`: Starter server and smoke tests
- `harbor_task/solution/solve.sh`: Oracle fix
- `harbor_task/tests/test.sh` and `test_outputs.py`: Isolated anti-reward-hacking verifier
- `verifiers_env/`: `verifiers`-compatible taskset and grader
- `runs/`: Verbatim smoke, null-baseline, naive partial fix, oracle, `verifiers_env`, and `mcp-store-gate` scan logs

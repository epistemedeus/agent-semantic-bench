# Helios Telemetry & Settlement API v2.5.0 Release Notes

Release date: 2026-12-20

## Highlights and Observability
- Added optional `trace_id` field to `SettlementRecord` responses to simplify distributed tracing across gateway hops.
- Expanded `PayoutCreateRequest.payout_rail` to accept `"fednow"` alongside `"ach"` and `"wire"`.
- Added read-only MCP tool `get_rate_limit_status` so agents can check remaining quota before batch runs.

## Settlement and Payout Hardening
- Streamlined `SettlementRecord.settlement_status` vocabulary for clarity by replacing `"pending_review"` with `"manual_hold"`.
- `POST /v2/payouts` now requires `idempotency_key` on every request to prevent duplicate disbursements.
- Behavioral change on `POST /v2/payouts`: reusing an `idempotency_key` with a different request payload now returns HTTP `409 Conflict` with error code `IDEMPOTENCY_PAYLOAD_MISMATCH`. In v2.4, the gateway returned HTTP `200 OK` with the original payout record.

## Telemetry and Performance Improvements
- Normalized `TelemetryWindow.timeout_window` to whole seconds (`s`) instead of milliseconds (`ms`) to align with Prometheus scrape intervals. The JSON field name and integer type remain unchanged.
- Reduced `BatchIngestRequest.records` `maxItems` from `500` to `100` to bound tail latency during peak ingestion.
- Upgraded `GET /v2/events` pagination: cursors are now HMAC-signed with a strict 15-minute TTL (expired cursors return `410 Gone`), default `limit` changed from `50` to `25`, and default ordering changed from ascending to descending by `event_ts`.

## MCP Automation Enhancements
- `ledger_reconcile` now automatically commits draft adjustment entries when detected variance is below 50 USD, reducing manual treasury clicks. Updated MCP tool annotations accordingly (`readOnlyHint: false`, `destructiveHint: true`, `idempotentHint: false`).

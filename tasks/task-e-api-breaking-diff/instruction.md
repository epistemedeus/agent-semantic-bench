# Helios Telemetry & Settlement API v2.4 -> v2.5 Migration Impact Assessment

## Objective
You are auditing the upcoming release of the **Helios Telemetry & Settlement API** from `v2.4.0` to `v2.5.0`.
Read every document in `/app/spec_pack/` and produce a strict, deterministic JSON migration impact report at `/app/output/migration_impact.json` (or the path specified by `OUTPUT_PATH` if set).

## Input Documents in `/app/spec_pack/`
1. `openapi_v2_4.json` and `openapi_v2_5.json` (OpenAPI 3.1.0 specifications)
2. `mcp_tools_v2_4.json` and `mcp_tools_v2_5.json` (MCP `tools/list` payloads)
3. `changelog_v2_5.md` (Engineering release notes for v2.5.0)
4. `client_usage_inventory.json` (Downstream SDK and consumer usage manifest)
5. `output_schema.json` (JSON Schema for the output file)
6. `validate_format.py` (Lightweight format and sorting validator; does NOT verify semantic correctness)

## Classification Rules

### 1. Breaking Change Categories
Classify each breaking change into one of these exact `category` values:
- `enum_value_removed`: An existing enum value is removed from a response or shared schema.
- `optional_to_required`: A previously optional request field or MCP tool input property becomes required.
- `unit_changed`: A numeric field keeps its type and name, but its measurement unit changes (for example, milliseconds to seconds).
- `pagination_semantics_changed`: Cursor lifetime, signing/expiration behavior, default page size, or sort ordering changes on a paginated endpoint.
- `mcp_annotation_safety_regression`: An MCP tool weakens its safety annotations (for example, `readOnlyHint` changes from `true` to `false`, `destructiveHint` changes from `false` to `true`, or `idempotentHint` changes from `true` to `false`).
- `constraint_tightened`: A request constraint becomes stricter (for example, `maxItems` or `maximum` is reduced).
- `nullable_removed`: A previously nullable field no longer allows `null`.
- `error_contract_changed`: Runtime HTTP status code or error-handling behavior changes for an existing request condition.

### 2. Surface Values
Assign `surface` as one of:
- `openapi`: Change is visible in `openapi_v2_4.json` vs `openapi_v2_5.json` (even if also noted in `changelog_v2_5.md`).
- `mcp`: Change is visible in `mcp_tools_v2_4.json` vs `mcp_tools_v2_5.json` (even if also noted in `changelog_v2_5.md`).
- `changelog`: Runtime behavioral or error-contract change documented in `changelog_v2_5.md` whose structural OpenAPI status keys did not change.

### 3. Canonical IDs and Target Paths
Every entry in `breaking_changes` MUST have:
- `id`: `"<surface>:<target_path>:<category>"`
- `target_path` conventions:
  - OpenAPI component schema property: `components.schemas.<SchemaName>.properties.<field_name>`
  - OpenAPI endpoint parameter: `paths.<path>.<method>.parameters.<param_name>`
  - Changelog-only endpoint response behavior: `paths.<path>.<method>.responses.<behavior_key>` (use `duplicate_idempotency_key` for the duplicate idempotency key payload mismatch behavior on `POST /v2/payouts`)
  - MCP tool annotations: `tools.<tool_name>.annotations`
  - MCP tool input property: `tools.<tool_name>.inputSchema.properties.<field_name>`

Sort `breaking_changes` lexicographically by `id`.

### 4. Affected Clients Rule
Derive `affected_clients` (lexicographically sorted unique client IDs) strictly from `client_usage_inventory.json`:
- Include a client ONLY if its recorded usage actually triggers or relies on the broken contract:
  - For `enum_value_removed` on `settlement_status`: clients whose `SettlementRecord` usage expects `"pending_review"`.
  - For `optional_to_required` on `PayoutCreateRequest.idempotency_key`: clients calling `POST /v2/payouts` with `sends_idempotency_key == false`.
  - For `unit_changed` on `TelemetryWindow.timeout_window`: clients whose `POST /v2/telemetry/batch` usage sends `timeout_window`.
  - For `pagination_semantics_changed` on `GET /v2/events`: clients calling `GET /v2/events` with `uses_long_lived_cursor == true` OR `assumes_ascending_order == true`.
  - For `mcp_annotation_safety_regression` on `ledger_reconcile`: clients calling MCP tool `ledger_reconcile` with `assumes_read_only == true`.
  - For `optional_to_required` on `export_audit_bundle.signing_key_id`: clients calling MCP tool `export_audit_bundle` with `sends_signing_key_id == false`.
  - For `constraint_tightened` on `BatchIngestRequest.records` (`maxItems: 500 -> 100`): clients calling `POST /v2/telemetry/batch` with `max_batch_size > 100`.
  - For `error_contract_changed` on `POST /v2/payouts` duplicate idempotency key: clients calling `POST /v2/payouts` with `handles_409_idempotency_mismatch == false`.
- Do NOT include clients whose usage is unaffected (for example, a client sending batches of 50 records is unaffected by `maxItems: 100`).

### 5. Deterministic Severity Rubric
Assign `severity` strictly by this rule:
- `critical`: `category` is `unit_changed` or `mcp_annotation_safety_regression`, OR (`affected_clients` contains at least one `tier0` client AND `category` is in `["enum_value_removed", "optional_to_required", "pagination_semantics_changed"]`).
- `high`: Not `critical`, AND `affected_clients` contains at least one `tier0` or `tier1` client.
- `medium`: Not `critical` and not `high`.

### 6. Source Documents
For each breaking change, `source_docs` MUST be the lexicographically sorted list of filenames in `/app/spec_pack/` that establish the change and its client impact (always including `client_usage_inventory.json`, plus the relevant v2.4/v2.5 spec pair when applicable, and `changelog_v2_5.md` when the change is mentioned there).

### 7. Non-Breaking Decoys
The v2.5 release also includes benign, backward-compatible additions. Do NOT include them in `breaking_changes`. Instead, confirm them in `non_breaking_decoys_verified` (lexicographically sorted list of canonical IDs `"<surface>:<target_path>:<change_kind>"`):
- `optional_response_field_added`
- `request_enum_value_added`
- `optional_mcp_tool_added`

## Verification
Before finishing, run:
```bash
python3 /app/spec_pack/validate_format.py /app/output/migration_impact.json
```
Note that `validate_format.py` checks JSON schema conformance and list sorting only.

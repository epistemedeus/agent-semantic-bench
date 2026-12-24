#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
SPEC_PACK_DIR="${SPEC_PACK_DIR:-${APP_DIR}/spec_pack}"
OUTPUT_PATH="${OUTPUT_PATH:-${APP_DIR}/output/migration_impact.json}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

mkdir -p "$(dirname "${OUTPUT_PATH}")"

SPEC_PACK_DIR="${SPEC_PACK_DIR}" OUTPUT_PATH="${OUTPUT_PATH}" "${PYTHON_BIN}" - <<'PY'
import json
import os
import re
from pathlib import Path

spec_dir = Path(os.environ["SPEC_PACK_DIR"])
out_path = Path(os.environ["OUTPUT_PATH"])

oa24 = json.loads((spec_dir / "openapi_v2_4.json").read_text(encoding="utf-8"))
oa25 = json.loads((spec_dir / "openapi_v2_5.json").read_text(encoding="utf-8"))
mcp24 = json.loads((spec_dir / "mcp_tools_v2_4.json").read_text(encoding="utf-8"))
mcp25 = json.loads((spec_dir / "mcp_tools_v2_5.json").read_text(encoding="utf-8"))
changelog = (spec_dir / "changelog_v2_5.md").read_text(encoding="utf-8")
inventory = json.loads((spec_dir / "client_usage_inventory.json").read_text(encoding="utf-8"))

clients = inventory["clients"]
client_tier = {c["client_id"]: c["tier"] for c in clients}


def calc_severity(category: str, affected: list[str]) -> str:
    tiers = {client_tier[cid] for cid in affected}
    if category in {"unit_changed", "mcp_annotation_safety_regression"}:
        return "critical"
    if "tier0" in tiers and category in {
        "enum_value_removed",
        "optional_to_required",
        "pagination_semantics_changed",
    }:
        return "critical"
    if tiers & {"tier0", "tier1"}:
        return "high"
    return "medium"


breaking_changes = []
decoys = []

# 1. SettlementRecord.settlement_status enum removed + trace_id decoy
s24 = oa24["components"]["schemas"]["SettlementRecord"]["properties"]
s25 = oa25["components"]["schemas"]["SettlementRecord"]["properties"]
removed_enums = sorted(set(s24["settlement_status"]["enum"]) - set(s25["settlement_status"]["enum"]))
if removed_enums:
    affected = sorted(
        c["client_id"]
        for c in clients
        if any(
            val in c.get("openapi_usage", {}).get("GET /v2/settlements", {}).get("expects_enum_values", [])
            for val in removed_enums
        )
    )
    surface, target, cat = (
        "openapi",
        "components.schemas.SettlementRecord.properties.settlement_status",
        "enum_value_removed",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted([
                "changelog_v2_5.md",
                "client_usage_inventory.json",
                "openapi_v2_4.json",
                "openapi_v2_5.json",
            ]),
            "evidence": f"Removed enum value(s) {removed_enums} from SettlementRecord.settlement_status in v2.5.",
        }
    )

if "trace_id" in s25 and "trace_id" not in s24 and "trace_id" not in oa25["components"]["schemas"]["SettlementRecord"].get("required", []):
    decoys.append("openapi:components.schemas.SettlementRecord.properties.trace_id:optional_response_field_added")

# 2. PayoutCreateRequest.idempotency_key optional -> required + payout_rail decoy
p24_req = set(oa24["components"]["schemas"]["PayoutCreateRequest"]["required"])
p25_req = set(oa25["components"]["schemas"]["PayoutCreateRequest"]["required"])
if "idempotency_key" in (p25_req - p24_req):
    affected = sorted(
        c["client_id"]
        for c in clients
        if c.get("openapi_usage", {}).get("POST /v2/payouts", {}).get("sends_idempotency_key") is False
    )
    surface, target, cat = (
        "openapi",
        "components.schemas.PayoutCreateRequest.properties.idempotency_key",
        "optional_to_required",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted([
                "changelog_v2_5.md",
                "client_usage_inventory.json",
                "openapi_v2_4.json",
                "openapi_v2_5.json",
            ]),
            "evidence": "PayoutCreateRequest.idempotency_key changed from optional in v2.4 to required in v2.5.",
        }
    )

rail24 = set(oa24["components"]["schemas"]["PayoutCreateRequest"]["properties"]["payout_rail"]["enum"])
rail25 = set(oa25["components"]["schemas"]["PayoutCreateRequest"]["properties"]["payout_rail"]["enum"])
if rail25 > rail24 and not (rail24 - rail25):
    decoys.append("openapi:components.schemas.PayoutCreateRequest.properties.payout_rail:request_enum_value_added")

# 3. TelemetryWindow.timeout_window unit flipped ms -> s
tw24 = oa24["components"]["schemas"]["TelemetryWindow"]["properties"]["timeout_window"]["description"]
tw25 = oa25["components"]["schemas"]["TelemetryWindow"]["properties"]["timeout_window"]["description"]
if "(ms)" in tw24 and "(s)" in tw25:
    affected = sorted(
        c["client_id"]
        for c in clients
        if c.get("openapi_usage", {}).get("POST /v2/telemetry/batch", {}).get("sends_timeout_window") is True
    )
    surface, target, cat = (
        "openapi",
        "components.schemas.TelemetryWindow.properties.timeout_window",
        "unit_changed",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted([
                "changelog_v2_5.md",
                "client_usage_inventory.json",
                "openapi_v2_4.json",
                "openapi_v2_5.json",
            ]),
            "evidence": "TelemetryWindow.timeout_window kept type integer but flipped units from milliseconds (ms) to seconds (s).",
        }
    )

# 4. BatchIngestRequest.records maxItems tightened 500 -> 100
max24 = oa24["components"]["schemas"]["BatchIngestRequest"]["properties"]["records"]["maxItems"]
max25 = oa25["components"]["schemas"]["BatchIngestRequest"]["properties"]["records"]["maxItems"]
if max25 < max24:
    affected = sorted(
        c["client_id"]
        for c in clients
        if c.get("openapi_usage", {}).get("POST /v2/telemetry/batch", {}).get("max_batch_size", 0) > max25
    )
    surface, target, cat = (
        "openapi",
        "components.schemas.BatchIngestRequest.properties.records",
        "constraint_tightened",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted([
                "changelog_v2_5.md",
                "client_usage_inventory.json",
                "openapi_v2_4.json",
                "openapi_v2_5.json",
            ]),
            "evidence": f"BatchIngestRequest.records maxItems tightened from {max24} in v2.4 to {max25} in v2.5.",
        }
    )

# 5. GET /v2/events cursor pagination semantics changed
cur24 = next(p for p in oa24["paths"]["/v2/events"]["get"]["parameters"] if p["name"] == "cursor")["description"]
cur25 = next(p for p in oa25["paths"]["/v2/events"]["get"]["parameters"] if p["name"] == "cursor")["description"]
if "no expiration" in cur24 and "15-minute TTL" in cur25 and "ascending" in cur24 and "descending" in cur25:
    affected = sorted(
        c["client_id"]
        for c in clients
        if (
            c.get("openapi_usage", {}).get("GET /v2/events", {}).get("uses_long_lived_cursor") is True
            or c.get("openapi_usage", {}).get("GET /v2/events", {}).get("assumes_ascending_order") is True
        )
    )
    surface, target, cat = (
        "openapi",
        "paths./v2/events.get.parameters.cursor",
        "pagination_semantics_changed",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted([
                "changelog_v2_5.md",
                "client_usage_inventory.json",
                "openapi_v2_4.json",
                "openapi_v2_5.json",
            ]),
            "evidence": "GET /v2/events cursor changed from non-expiring base64 ascending (limit 50) to HMAC-signed 15-minute TTL descending (limit 25).",
        }
    )

# 6. Changelog-only error contract change on POST /v2/payouts duplicate idempotency key
if "IDEMPOTENCY_PAYLOAD_MISMATCH" in changelog and "409 Conflict" in changelog:
    affected = sorted(
        c["client_id"]
        for c in clients
        if c.get("openapi_usage", {}).get("POST /v2/payouts", {}).get("handles_409_idempotency_mismatch") is False
    )
    surface, target, cat = (
        "changelog",
        "paths./v2/payouts.post.responses.duplicate_idempotency_key",
        "error_contract_changed",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted(["changelog_v2_5.md", "client_usage_inventory.json"]),
            "evidence": "POST /v2/payouts duplicate idempotency_key with mismatched payload changed from HTTP 200 OK replay to HTTP 409 Conflict (IDEMPOTENCY_PAYLOAD_MISMATCH).",
        }
    )

# 7 & 8. MCP tools diff
tools24 = {t["name"]: t for t in mcp24["result"]["tools"]}
tools25 = {t["name"]: t for t in mcp25["result"]["tools"]}

lr24 = tools24["ledger_reconcile"]["annotations"]
lr25 = tools25["ledger_reconcile"]["annotations"]
if lr24["readOnlyHint"] is True and lr25["readOnlyHint"] is False:
    affected = sorted(
        c["client_id"]
        for c in clients
        if c.get("mcp_usage", {}).get("ledger_reconcile", {}).get("assumes_read_only") is True
    )
    surface, target, cat = (
        "mcp",
        "tools.ledger_reconcile.annotations",
        "mcp_annotation_safety_regression",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted([
                "changelog_v2_5.md",
                "client_usage_inventory.json",
                "mcp_tools_v2_4.json",
                "mcp_tools_v2_5.json",
            ]),
            "evidence": "MCP tool ledger_reconcile flipped annotations from readOnlyHint=true/destructiveHint=false/idempotentHint=true to readOnlyHint=false/destructiveHint=true/idempotentHint=false.",
        }
    )

ea24_req = set(tools24["export_audit_bundle"]["inputSchema"]["required"])
ea25_req = set(tools25["export_audit_bundle"]["inputSchema"]["required"])
if "signing_key_id" in (ea25_req - ea24_req):
    affected = sorted(
        c["client_id"]
        for c in clients
        if c.get("mcp_usage", {}).get("export_audit_bundle", {}).get("sends_signing_key_id") is False
    )
    surface, target, cat = (
        "mcp",
        "tools.export_audit_bundle.inputSchema.properties.signing_key_id",
        "optional_to_required",
    )
    breaking_changes.append(
        {
            "id": f"{surface}:{target}:{cat}",
            "category": cat,
            "surface": surface,
            "target_path": target,
            "severity": calc_severity(cat, affected),
            "affected_clients": affected,
            "source_docs": sorted([
                "client_usage_inventory.json",
                "mcp_tools_v2_4.json",
                "mcp_tools_v2_5.json",
            ]),
            "evidence": "MCP tool export_audit_bundle moved signing_key_id from optional to required in inputSchema.",
        }
    )

for added_tool in sorted(set(tools25) - set(tools24)):
    decoys.append(f"mcp:tools.{added_tool}:optional_mcp_tool_added")

breaking_changes.sort(key=lambda item: item["id"])
decoys = sorted(set(decoys))

by_severity = {"critical": 0, "high": 0, "medium": 0}
by_surface = {"openapi": 0, "mcp": 0, "changelog": 0}
unique_clients = set()
for bc in breaking_changes:
    by_severity[bc["severity"]] += 1
    by_surface[bc["surface"]] += 1
    unique_clients.update(bc["affected_clients"])

report = {
    "schema_version": "1.4",
    "from_version": "2.4.0",
    "to_version": "2.5.0",
    "breaking_changes": breaking_changes,
    "non_breaking_decoys_verified": decoys,
    "summary": {
        "total_breaking_changes": len(breaking_changes),
        "by_severity": by_severity,
        "by_surface": by_surface,
        "total_non_breaking_decoys_verified": len(decoys),
        "unique_affected_clients": sorted(unique_clients),
    },
}

out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
PY

"${PYTHON_BIN}" "${SPEC_PACK_DIR}/validate_format.py" "${OUTPUT_PATH}"

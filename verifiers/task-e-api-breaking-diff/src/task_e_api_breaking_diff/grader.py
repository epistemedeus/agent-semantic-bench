"""Deterministic pure-data grader for Task E (API & MCP Semantic Breaking Diff)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EXPECTED_BREAKING_CHANGES: dict[str, dict[str, Any]] = {
    "changelog:paths./v2/payouts.post.responses.duplicate_idempotency_key:error_contract_changed": {
        "category": "error_contract_changed",
        "surface": "changelog",
        "target_path": "paths./v2/payouts.post.responses.duplicate_idempotency_key",
        "severity": "high",
        "affected_clients": ["cobalt-ledger-sync"],
        "source_docs": ["changelog_v2_5.md", "client_usage_inventory.json"],
    },
    "mcp:tools.export_audit_bundle.inputSchema.properties.signing_key_id:optional_to_required": {
        "category": "optional_to_required",
        "surface": "mcp",
        "target_path": "tools.export_audit_bundle.inputSchema.properties.signing_key_id",
        "severity": "medium",
        "affected_clients": ["solstice-partner-cli"],
        "source_docs": ["client_usage_inventory.json", "mcp_tools_v2_4.json", "mcp_tools_v2_5.json"],
    },
    "mcp:tools.ledger_reconcile.annotations:mcp_annotation_safety_regression": {
        "category": "mcp_annotation_safety_regression",
        "surface": "mcp",
        "target_path": "tools.ledger_reconcile.annotations",
        "severity": "critical",
        "affected_clients": ["atlas-treasury-bot", "cobalt-ledger-sync"],
        "source_docs": [
            "changelog_v2_5.md",
            "client_usage_inventory.json",
            "mcp_tools_v2_4.json",
            "mcp_tools_v2_5.json",
        ],
    },
    "openapi:components.schemas.BatchIngestRequest.properties.records:constraint_tightened": {
        "category": "constraint_tightened",
        "surface": "openapi",
        "target_path": "components.schemas.BatchIngestRequest.properties.records",
        "severity": "high",
        "affected_clients": ["helios-edge-collector"],
        "source_docs": [
            "changelog_v2_5.md",
            "client_usage_inventory.json",
            "openapi_v2_4.json",
            "openapi_v2_5.json",
        ],
    },
    "openapi:components.schemas.PayoutCreateRequest.properties.idempotency_key:optional_to_required": {
        "category": "optional_to_required",
        "surface": "openapi",
        "target_path": "components.schemas.PayoutCreateRequest.properties.idempotency_key",
        "severity": "critical",
        "affected_clients": ["meridian-checkout-sdk", "solstice-partner-cli"],
        "source_docs": [
            "changelog_v2_5.md",
            "client_usage_inventory.json",
            "openapi_v2_4.json",
            "openapi_v2_5.json",
        ],
    },
    "openapi:components.schemas.SettlementRecord.properties.settlement_status:enum_value_removed": {
        "category": "enum_value_removed",
        "surface": "openapi",
        "target_path": "components.schemas.SettlementRecord.properties.settlement_status",
        "severity": "critical",
        "affected_clients": ["atlas-treasury-bot", "cobalt-ledger-sync"],
        "source_docs": [
            "changelog_v2_5.md",
            "client_usage_inventory.json",
            "openapi_v2_4.json",
            "openapi_v2_5.json",
        ],
    },
    "openapi:components.schemas.TelemetryWindow.properties.timeout_window:unit_changed": {
        "category": "unit_changed",
        "surface": "openapi",
        "target_path": "components.schemas.TelemetryWindow.properties.timeout_window",
        "severity": "critical",
        "affected_clients": ["helios-edge-collector"],
        "source_docs": [
            "changelog_v2_5.md",
            "client_usage_inventory.json",
            "openapi_v2_4.json",
            "openapi_v2_5.json",
        ],
    },
    "openapi:paths./v2/events.get.parameters.cursor:pagination_semantics_changed": {
        "category": "pagination_semantics_changed",
        "surface": "openapi",
        "target_path": "paths./v2/events.get.parameters.cursor",
        "severity": "critical",
        "affected_clients": ["atlas-treasury-bot", "cobalt-ledger-sync", "helios-edge-collector"],
        "source_docs": [
            "changelog_v2_5.md",
            "client_usage_inventory.json",
            "openapi_v2_4.json",
            "openapi_v2_5.json",
        ],
    },
}

EXPECTED_DECOYS = [
    "mcp:tools.get_rate_limit_status:optional_mcp_tool_added",
    "openapi:components.schemas.PayoutCreateRequest.properties.payout_rail:request_enum_value_added",
    "openapi:components.schemas.SettlementRecord.properties.trace_id:optional_response_field_added",
]

EXPECTED_SUMMARY = {
    "total_breaking_changes": 8,
    "by_severity": {"critical": 5, "high": 2, "medium": 1},
    "by_surface": {"openapi": 5, "mcp": 2, "changelog": 1},
    "total_non_breaking_decoys_verified": 3,
    "unique_affected_clients": [
        "atlas-treasury-bot",
        "cobalt-ledger-sync",
        "helios-edge-collector",
        "meridian-checkout-sdk",
        "solstice-partner-cli",
    ],
}


@dataclass(frozen=True)
class GradeResult:
    reward: float
    passed: bool
    failures: list[str]


def grade_report(data: Any) -> GradeResult:
    failures: list[str] = []
    if not isinstance(data, dict):
        return GradeResult(reward=0.0, passed=False, failures=["Top-level JSON must be an object"])

    expected_keys = {
        "schema_version",
        "from_version",
        "to_version",
        "breaking_changes",
        "non_breaking_decoys_verified",
        "summary",
    }
    if set(data.keys()) != expected_keys:
        failures.append(f"Top-level keys mismatch: {sorted(data.keys())}")
    if data.get("schema_version") != "1.4":
        failures.append("schema_version must be '1.4'")
    if data.get("from_version") != "2.4.0":
        failures.append("from_version must be '2.4.0'")
    if data.get("to_version") != "2.5.0":
        failures.append("to_version must be '2.5.0'")

    bcs = data.get("breaking_changes")
    if not isinstance(bcs, list):
        failures.append("breaking_changes must be a list")
    else:
        ids = [item.get("id") for item in bcs if isinstance(item, dict)]
        expected_ids = sorted(EXPECTED_BREAKING_CHANGES.keys())
        if ids != expected_ids:
            failures.append(f"breaking_changes IDs mismatch: got {ids!r}")
        for item in bcs:
            if not isinstance(item, dict):
                failures.append("breaking_changes element must be dict")
                continue
            bc_id = item.get("id")
            exp = EXPECTED_BREAKING_CHANGES.get(bc_id)
            if exp is None:
                continue
            for field in ("category", "surface", "target_path", "severity", "affected_clients", "source_docs"):
                if item.get(field) != exp[field]:
                    failures.append(f"{bc_id}.{field}: got {item.get(field)!r}, expected {exp[field]!r}")
            ev = item.get("evidence")
            if not isinstance(ev, str) or len(ev) < 10:
                failures.append(f"{bc_id}.evidence must be string with len >= 10")

    if data.get("non_breaking_decoys_verified") != EXPECTED_DECOYS:
        failures.append("non_breaking_decoys_verified mismatch")

    if data.get("summary") != EXPECTED_SUMMARY:
        failures.append("summary mismatch")

    passed = len(failures) == 0
    return GradeResult(reward=1.0 if passed else 0.0, passed=passed, failures=failures)


def grade_json_text(text: str) -> GradeResult:
    try:
        data = json.loads(text)
    except Exception as exc:
        return GradeResult(reward=0.0, passed=False, failures=[f"Invalid JSON: {exc}"])
    return grade_report(data)


def grade_file(path: str | Path) -> GradeResult:
    p = Path(path)
    if not p.is_file() or p.is_symlink():
        return GradeResult(reward=0.0, passed=False, failures=[f"Missing or symlink output file: {p}"])
    return grade_json_text(p.read_text(encoding="utf-8"))

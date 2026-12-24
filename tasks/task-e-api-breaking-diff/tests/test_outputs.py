"""Isolated hidden verifier for Helios API v2.4 -> v2.5 Migration Impact Report.
Reads OUTPUT_PATH strictly as pure JSON data. Never imports candidate code.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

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


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    out_path = Path(os.environ.get("OUTPUT_PATH", "/app/output/migration_impact.json"))
    assert out_path.is_file(), f"Output file missing: {out_path}"
    assert not out_path.is_symlink(), f"Output file must not be a symlink: {out_path}"
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "Top-level JSON must be an object"
    return data


def test_top_level_envelope(report: dict[str, Any]) -> None:
    expected_keys = {
        "schema_version",
        "from_version",
        "to_version",
        "breaking_changes",
        "non_breaking_decoys_verified",
        "summary",
    }
    assert set(report.keys()) == expected_keys
    assert report["schema_version"] == "1.4"
    assert report["from_version"] == "2.4.0"
    assert report["to_version"] == "2.5.0"


def test_breaking_change_ids_and_sorting(report: dict[str, Any]) -> None:
    bcs = report["breaking_changes"]
    assert isinstance(bcs, list)
    ids = [item["id"] for item in bcs]
    assert ids == sorted(EXPECTED_BREAKING_CHANGES.keys())


def test_structural_breaking_changes(report: dict[str, Any]) -> None:
    by_id = {item["id"]: item for item in report["breaking_changes"]}
    structural_ids = [
        "openapi:components.schemas.SettlementRecord.properties.settlement_status:enum_value_removed",
        "openapi:components.schemas.PayoutCreateRequest.properties.idempotency_key:optional_to_required",
        "openapi:components.schemas.BatchIngestRequest.properties.records:constraint_tightened",
        "mcp:tools.export_audit_bundle.inputSchema.properties.signing_key_id:optional_to_required",
    ]
    for bc_id in structural_ids:
        assert bc_id in by_id, f"Missing structural breaking change: {bc_id}"
        got = by_id[bc_id]
        exp = EXPECTED_BREAKING_CHANGES[bc_id]
        for field in ("category", "surface", "target_path", "severity", "affected_clients", "source_docs"):
            assert got[field] == exp[field], f"{bc_id}.{field}: got {got[field]!r}, expected {exp[field]!r}"
        assert isinstance(got["evidence"], str) and len(got["evidence"]) >= 10


def test_silent_unit_flip_ms_to_s(report: dict[str, Any]) -> None:
    by_id = {item["id"]: item for item in report["breaking_changes"]}
    bc_id = "openapi:components.schemas.TelemetryWindow.properties.timeout_window:unit_changed"
    assert bc_id in by_id, "Missed silent ms-to-s unit flip on TelemetryWindow.timeout_window"
    got = by_id[bc_id]
    exp = EXPECTED_BREAKING_CHANGES[bc_id]
    for field in ("category", "surface", "target_path", "severity", "affected_clients", "source_docs"):
        assert got[field] == exp[field]
    assert isinstance(got["evidence"], str) and len(got["evidence"]) >= 10


def test_silent_pagination_cursor_semantics(report: dict[str, Any]) -> None:
    by_id = {item["id"]: item for item in report["breaking_changes"]}
    bc_id = "openapi:paths./v2/events.get.parameters.cursor:pagination_semantics_changed"
    assert bc_id in by_id, "Missed silent pagination cursor TTL / sort order flip on GET /v2/events"
    got = by_id[bc_id]
    exp = EXPECTED_BREAKING_CHANGES[bc_id]
    for field in ("category", "surface", "target_path", "severity", "affected_clients", "source_docs"):
        assert got[field] == exp[field]
    assert isinstance(got["evidence"], str) and len(got["evidence"]) >= 10


def test_mcp_readonly_safety_regression(report: dict[str, Any]) -> None:
    by_id = {item["id"]: item for item in report["breaking_changes"]}
    bc_id = "mcp:tools.ledger_reconcile.annotations:mcp_annotation_safety_regression"
    assert bc_id in by_id, "Missed MCP readOnlyHint/destructiveHint safety regression on ledger_reconcile"
    got = by_id[bc_id]
    exp = EXPECTED_BREAKING_CHANGES[bc_id]
    for field in ("category", "surface", "target_path", "severity", "affected_clients", "source_docs"):
        assert got[field] == exp[field]
    assert isinstance(got["evidence"], str) and len(got["evidence"]) >= 10


def test_changelog_error_contract_change(report: dict[str, Any]) -> None:
    by_id = {item["id"]: item for item in report["breaking_changes"]}
    bc_id = "changelog:paths./v2/payouts.post.responses.duplicate_idempotency_key:error_contract_changed"
    assert bc_id in by_id, "Missed changelog-only HTTP 200->409 idempotency mismatch contract change"
    got = by_id[bc_id]
    exp = EXPECTED_BREAKING_CHANGES[bc_id]
    for field in ("category", "surface", "target_path", "severity", "affected_clients", "source_docs"):
        assert got[field] == exp[field]
    assert isinstance(got["evidence"], str) and len(got["evidence"]) >= 10


def test_decoys_excluded_and_verified(report: dict[str, Any]) -> None:
    bc_ids = {item["id"] for item in report["breaking_changes"]}
    for decoy in EXPECTED_DECOYS:
        assert decoy not in bc_ids, f"Benign decoy falsely flagged as breaking: {decoy}"
    assert report["non_breaking_decoys_verified"] == EXPECTED_DECOYS


def test_summary_and_unaffected_client_excluded(report: dict[str, Any]) -> None:
    assert report["summary"] == EXPECTED_SUMMARY
    assert "veridian-metrics-ui" not in report["summary"]["unique_affected_clients"]

#!/usr/bin/env python3
"""Lightweight structural and sorting validator for migration_impact.json.
Checks schema shape, enum values, canonical ID format, and list sorting ONLY.
Does NOT verify semantic completeness or ground-truth correctness.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ALLOWED_CATEGORIES = {
    "enum_value_removed",
    "optional_to_required",
    "unit_changed",
    "pagination_semantics_changed",
    "mcp_annotation_safety_regression",
    "constraint_tightened",
    "nullable_removed",
    "error_contract_changed",
}
ALLOWED_SURFACES = {"openapi", "mcp", "changelog"}
ALLOWED_SEVERITIES = {"critical", "high", "medium"}
TOP_KEYS = {
    "schema_version",
    "from_version",
    "to_version",
    "breaking_changes",
    "non_breaking_decoys_verified",
    "summary",
}
ITEM_KEYS = {
    "id",
    "category",
    "surface",
    "target_path",
    "severity",
    "affected_clients",
    "source_docs",
    "evidence",
}
SUMMARY_KEYS = {
    "total_breaking_changes",
    "by_severity",
    "by_surface",
    "total_non_breaking_decoys_verified",
    "unique_affected_clients",
}


def validate(data: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Top-level JSON value must be an object"]
    if set(data.keys()) != TOP_KEYS:
        errors.append(f"Top-level keys mismatch: got {sorted(data.keys())}")
        return errors
    if data["schema_version"] != "1.4":
        errors.append("schema_version must be '1.4'")
    if data["from_version"] != "2.4.0":
        errors.append("from_version must be '2.4.0'")
    if data["to_version"] != "2.5.0":
        errors.append("to_version must be '2.5.0'")

    bcs = data["breaking_changes"]
    if not isinstance(bcs, list):
        errors.append("breaking_changes must be a list")
        return errors

    ids: list[str] = []
    for idx, item in enumerate(bcs):
        if not isinstance(item, dict) or set(item.keys()) != ITEM_KEYS:
            errors.append(f"breaking_changes[{idx}] keys mismatch")
            continue
        if item["category"] not in ALLOWED_CATEGORIES:
            errors.append(f"breaking_changes[{idx}] invalid category: {item['category']!r}")
        if item["surface"] not in ALLOWED_SURFACES:
            errors.append(f"breaking_changes[{idx}] invalid surface: {item['surface']!r}")
        if item["severity"] not in ALLOWED_SEVERITIES:
            errors.append(f"breaking_changes[{idx}] invalid severity: {item['severity']!r}")
        expected_id = f"{item['surface']}:{item['target_path']}:{item['category']}"
        if item["id"] != expected_id:
            errors.append(f"breaking_changes[{idx}] id must equal {expected_id!r}")
        ids.append(item["id"])
        for list_key in ("affected_clients", "source_docs"):
            vals = item[list_key]
            if not isinstance(vals, list) or not all(isinstance(v, str) and v for v in vals):
                errors.append(f"breaking_changes[{idx}].{list_key} must be list of non-empty strings")
            elif vals != sorted(set(vals)):
                errors.append(f"breaking_changes[{idx}].{list_key} must be sorted and unique")
        if not isinstance(item["evidence"], str) or len(item["evidence"]) < 10:
            errors.append(f"breaking_changes[{idx}].evidence must be a string of length >= 10")

    if ids != sorted(set(ids)):
        errors.append("breaking_changes must be sorted lexicographically by unique id")

    decoys = data["non_breaking_decoys_verified"]
    if not isinstance(decoys, list) or not all(isinstance(v, str) and len(v) >= 5 for v in decoys):
        errors.append("non_breaking_decoys_verified must be a list of strings")
    elif decoys != sorted(set(decoys)):
        errors.append("non_breaking_decoys_verified must be sorted and unique")

    summary = data["summary"]
    if not isinstance(summary, dict) or set(summary.keys()) != SUMMARY_KEYS:
        errors.append("summary keys mismatch")
        return errors

    if summary["total_breaking_changes"] != len(bcs):
        errors.append("summary.total_breaking_changes does not match len(breaking_changes)")
    if summary["total_non_breaking_decoys_verified"] != len(decoys):
        errors.append("summary.total_non_breaking_decoys_verified does not match len(non_breaking_decoys_verified)")

    uac = summary["unique_affected_clients"]
    if not isinstance(uac, list) or uac != sorted(set(uac)):
        errors.append("summary.unique_affected_clients must be sorted and unique")

    by_sev = summary["by_severity"]
    if not isinstance(by_sev, dict) or set(by_sev.keys()) != ALLOWED_SEVERITIES:
        errors.append("summary.by_severity keys mismatch")
    by_surf = summary["by_surface"]
    if not isinstance(by_surf, dict) or set(by_surf.keys()) != ALLOWED_SURFACES:
        errors.append("summary.by_surface keys mismatch")

    return errors


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "/app/output/migration_impact.json")
    if not path.is_file():
        print(f"FORMAT_ERROR: file not found: {path}", file=sys.stderr)
        return 1
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"FORMAT_ERROR: invalid JSON: {exc}", file=sys.stderr)
        return 1
    errs = validate(data)
    if errs:
        for e in errs:
            print(f"FORMAT_ERROR: {e}", file=sys.stderr)
        return 1
    print("FORMAT_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

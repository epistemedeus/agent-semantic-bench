#!/usr/bin/env python3
"""Lightweight structural format validator for reconciliation.json.
Checks schema structure, required keys, and basic types ONLY.
Does NOT check arithmetic accuracy, deduplication correctness, or discrepancy completeness.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REQUIRED_TOP_KEYS = {
    "schema_version",
    "merchant",
    "period_start",
    "period_end",
    "blended_total_forbidden",
    "rails",
    "discrepancies",
}

REQUIRED_RAIL_KEYS = {
    "currency",
    "minor_unit_name",
    "decimal_places",
    "gross_inflow_minor",
    "gross_inflow_decimal",
    "refunds_minor",
    "refunds_decimal",
    "disputes_net_minor",
    "disputes_net_decimal",
    "fees_minor",
    "fees_decimal",
    "net_settled_minor",
    "net_settled_decimal",
    "duplicate_events_dropped_count",
    "duplicate_event_ids",
    "matched_order_count",
}

REQUIRED_DISC_KEYS = {
    "discrepancy_id",
    "code",
    "rail",
    "reference_id",
    "delta_minor",
    "delta_decimal",
    "summary",
}

VALID_DISC_CODES = {
    "DISCREPANCY_OVER_REFUND",
    "DISCREPANCY_UNMATCHED_ONCHAIN",
    "DISCREPANCY_RAIL_MISMATCH",
}


def is_strict_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def validate(path: Path) -> list[str]:
    errors: list[str] = []
    if not path.is_file():
        return [f"File not found: {path}"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"Invalid JSON: {exc}"]

    if not isinstance(data, dict):
        return ["Top-level JSON value must be an object"]

    if set(data.keys()) != REQUIRED_TOP_KEYS:
        errors.append(
            f"Top-level keys mismatch: expected {sorted(REQUIRED_TOP_KEYS)}, got {sorted(data.keys())}"
        )
        return errors

    if data["blended_total_forbidden"] is not True:
        errors.append("blended_total_forbidden must be boolean true")

    rails = data["rails"]
    if not isinstance(rails, dict) or set(rails.keys()) != {"USD", "USDC", "OUSD"}:
        errors.append("rails must be an object with exact keys USD, USDC, OUSD")
    else:
        for rail_name in ("USD", "USDC", "OUSD"):
            bucket = rails[rail_name]
            if not isinstance(bucket, dict):
                errors.append(f"rails.{rail_name} must be an object")
                continue
            if set(bucket.keys()) != REQUIRED_RAIL_KEYS:
                errors.append(f"rails.{rail_name} keys mismatch")
                continue
            dp = 2 if rail_name == "USD" else 6
            dec_pat = re.compile(rf"^-?[0-9]+\.[0-9]{{{dp}}}$")
            for k in (
                "gross_inflow_minor",
                "refunds_minor",
                "disputes_net_minor",
                "fees_minor",
                "net_settled_minor",
                "duplicate_events_dropped_count",
                "matched_order_count",
            ):
                if not is_strict_int(bucket[k]):
                    errors.append(f"rails.{rail_name}.{k} must be an integer")
            for k in (
                "gross_inflow_decimal",
                "refunds_decimal",
                "disputes_net_decimal",
                "fees_decimal",
                "net_settled_decimal",
            ):
                if not isinstance(bucket[k], str) or not dec_pat.match(bucket[k]):
                    errors.append(f"rails.{rail_name}.{k} must be a {dp}dp decimal string")
            if not isinstance(bucket["duplicate_event_ids"], list) or not all(
                isinstance(x, str) for x in bucket["duplicate_event_ids"]
            ):
                errors.append(f"rails.{rail_name}.duplicate_event_ids must be list[str]")

    discs = data["discrepancies"]
    if not isinstance(discs, list):
        errors.append("discrepancies must be a list")
    else:
        for idx, item in enumerate(discs):
            if not isinstance(item, dict) or set(item.keys()) != REQUIRED_DISC_KEYS:
                errors.append(f"discrepancies[{idx}] keys mismatch")
                continue
            if item["code"] not in VALID_DISC_CODES:
                errors.append(f"discrepancies[{idx}].code invalid: {item['code']}")
            if item["rail"] not in {"USD", "USDC", "OUSD"}:
                errors.append(f"discrepancies[{idx}].rail invalid: {item['rail']}")
            if not is_strict_int(item["delta_minor"]):
                errors.append(f"discrepancies[{idx}].delta_minor must be an integer")
            if not isinstance(item["delta_decimal"], str):
                errors.append(f"discrepancies[{idx}].delta_decimal must be a string")
            if not isinstance(item["summary"], str) or len(item["summary"].strip()) < 5:
                errors.append(f"discrepancies[{idx}].summary must be a non-empty string")

    return errors


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: validate_format.py <path-to-reconciliation.json>", file=sys.stderr)
        return 2
    errs = validate(Path(sys.argv[1]))
    if errs:
        for e in errs:
            print(f"FORMAT_ERROR: {e}", file=sys.stderr)
        return 1
    print("FORMAT_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

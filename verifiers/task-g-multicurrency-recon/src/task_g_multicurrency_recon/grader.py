"""Deterministic pure-data grader for Task G (Multi-Rail Ledger Reconciliation)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EXPECTED_RAILS: dict[str, dict[str, Any]] = {
    "USD": {
        "currency": "USD",
        "minor_unit_name": "cents",
        "decimal_places": 2,
        "gross_inflow_minor": 377450,
        "gross_inflow_decimal": "3774.50",
        "refunds_minor": 91000,
        "refunds_decimal": "910.00",
        "disputes_net_minor": 50000,
        "disputes_net_decimal": "500.00",
        "fees_minor": 14126,
        "fees_decimal": "141.26",
        "net_settled_minor": 222324,
        "net_settled_decimal": "2223.24",
        "duplicate_events_dropped_count": 2,
        "duplicate_event_ids": ["evt_stripe_1001", "evt_stripe_1004"],
        "matched_order_count": 6,
    },
    "USDC": {
        "currency": "USDC",
        "minor_unit_name": "atomic_6dp",
        "decimal_places": 6,
        "gross_inflow_minor": 3430708341,
        "gross_inflow_decimal": "3430.708341",
        "refunds_minor": 125500005,
        "refunds_decimal": "125.500005",
        "disputes_net_minor": 0,
        "disputes_net_decimal": "0.000000",
        "fees_minor": 1828855,
        "fees_decimal": "1.828855",
        "net_settled_minor": 3303379481,
        "net_settled_decimal": "3303.379481",
        "duplicate_events_dropped_count": 1,
        "duplicate_event_ids": ["evt_base_2002"],
        "matched_order_count": 4,
    },
    "OUSD": {
        "currency": "OUSD",
        "minor_unit_name": "atomic_6dp",
        "decimal_places": 6,
        "gross_inflow_minor": 2650009000,
        "gross_inflow_decimal": "2650.009000",
        "refunds_minor": 220000000,
        "refunds_decimal": "220.000000",
        "disputes_net_minor": 0,
        "disputes_net_decimal": "0.000000",
        "fees_minor": 3975014,
        "fees_decimal": "3.975014",
        "net_settled_minor": 2426033986,
        "net_settled_decimal": "2426.033986",
        "duplicate_events_dropped_count": 1,
        "duplicate_event_ids": ["evt_tempo_3002"],
        "matched_order_count": 5,
    },
}

EXPECTED_DISCREPANCIES: list[dict[str, Any]] = [
    {
        "discrepancy_id": "DISCREPANCY_OVER_REFUND:USD:ch_vesp_1003",
        "code": "DISCREPANCY_OVER_REFUND",
        "rail": "USD",
        "reference_id": "ch_vesp_1003",
        "delta_minor": 5000,
        "delta_decimal": "50.00",
    },
    {
        "discrepancy_id": "DISCREPANCY_RAIL_MISMATCH:OUSD:ORD-4019",
        "code": "DISCREPANCY_RAIL_MISMATCH",
        "rail": "OUSD",
        "reference_id": "ORD-4019",
        "delta_minor": 350000000,
        "delta_decimal": "350.000000",
    },
    {
        "discrepancy_id": "DISCREPANCY_UNMATCHED_ONCHAIN:USDC:0xbase9999orphan0000000009",
        "code": "DISCREPANCY_UNMATCHED_ONCHAIN",
        "rail": "USDC",
        "reference_id": "0xbase9999orphan0000000009",
        "delta_minor": 73250007,
        "delta_decimal": "73.250007",
    },
]

REQUIRED_TOP_KEYS = {
    "schema_version",
    "merchant",
    "period_start",
    "period_end",
    "blended_total_forbidden",
    "rails",
    "discrepancies",
}


@dataclass(frozen=True)
class GradeResult:
    reward: float
    passed: bool
    failures: list[str]


def _is_strict_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def grade_report(data: Any) -> GradeResult:
    failures: list[str] = []
    if not isinstance(data, dict):
        return GradeResult(reward=0.0, passed=False, failures=["Top-level JSON must be an object"])

    if set(data.keys()) != REQUIRED_TOP_KEYS:
        failures.append(f"Top-level keys mismatch: {sorted(data.keys())}")
        return GradeResult(reward=0.0, passed=False, failures=failures)

    if data["schema_version"] != "1.0":
        failures.append("schema_version mismatch")
    if data["merchant"] != "Vespera Digital Commerce LLC":
        failures.append("merchant mismatch")
    if data["period_start"] != "2026-11-01" or data["period_end"] != "2026-11-30":
        failures.append("period mismatch")
    if data["blended_total_forbidden"] is not True:
        failures.append("blended_total_forbidden must be true")

    rails = data["rails"]
    if not isinstance(rails, dict) or set(rails.keys()) != {"USD", "USDC", "OUSD"}:
        failures.append("rails keys must be exact set USD, USDC, OUSD")
    else:
        for rail_name, expected in EXPECTED_RAILS.items():
            actual = rails[rail_name]
            if not isinstance(actual, dict):
                failures.append(f"rails.{rail_name} must be an object")
                continue
            for int_key in (
                "decimal_places",
                "gross_inflow_minor",
                "refunds_minor",
                "disputes_net_minor",
                "fees_minor",
                "net_settled_minor",
                "duplicate_events_dropped_count",
                "matched_order_count",
            ):
                if not _is_strict_int(actual.get(int_key)):
                    failures.append(f"rails.{rail_name}.{int_key} must be strict int")
            if actual != expected:
                failures.append(f"rails.{rail_name} values do not match ground truth")

    discs = data["discrepancies"]
    if not isinstance(discs, list) or len(discs) != len(EXPECTED_DISCREPANCIES):
        failures.append("discrepancies length mismatch")
    else:
        for idx, (actual, expected) in enumerate(zip(discs, EXPECTED_DISCREPANCIES)):
            if not isinstance(actual, dict):
                failures.append(f"discrepancies[{idx}] must be an object")
                continue
            if not _is_strict_int(actual.get("delta_minor")):
                failures.append(f"discrepancies[{idx}].delta_minor must be strict int")
            if not isinstance(actual.get("summary"), str) or len(actual["summary"].strip()) < 5:
                failures.append(f"discrepancies[{idx}].summary invalid")
            for k, v in expected.items():
                if actual.get(k) != v:
                    failures.append(f"discrepancies[{idx}].{k} mismatch")

    passed = len(failures) == 0
    return GradeResult(reward=1.0 if passed else 0.0, passed=passed, failures=failures)


def grade_json_text(text: str) -> GradeResult:
    try:
        data = json.loads(text)
    except Exception as exc:
        return GradeResult(reward=0.0, passed=False, failures=[f"Invalid JSON: {exc}"])
    return grade_report(data)


def grade_file(path: Path) -> GradeResult:
    if path.is_symlink():
        return GradeResult(reward=0.0, passed=False, failures=["Output path must not be a symlink"])
    if not path.is_file():
        return GradeResult(reward=0.0, passed=False, failures=[f"Missing file: {path}"])
    return grade_json_text(path.read_text(encoding="utf-8"))

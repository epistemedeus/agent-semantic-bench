"""Hidden adversarial verifier for Task G (Multi-Rail Ledger Reconciliation).
Reads OUTPUT_PATH strictly as pure JSON data. Never imports candidate code.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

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


def _is_strict_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    out_path = Path(os.environ.get("OUTPUT_PATH", "/app/output/reconciliation.json"))
    assert out_path.is_file(), f"Missing reconciliation output file: {out_path}"
    assert not out_path.is_symlink(), f"Output path must not be a symlink: {out_path}"
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "Top-level JSON value must be an object"
    return data


def test_top_level_metadata_and_zero_currency_mixing(report: dict[str, Any]) -> None:
    assert set(report.keys()) == REQUIRED_TOP_KEYS
    assert report["schema_version"] == "1.0"
    assert report["merchant"] == "Vespera Digital Commerce LLC"
    assert report["period_start"] == "2026-11-01"
    assert report["period_end"] == "2026-11-30"
    assert report["blended_total_forbidden"] is True
    assert isinstance(report["rails"], dict)
    assert set(report["rails"].keys()) == {"USD", "USDC", "OUSD"}


@pytest.mark.parametrize("rail_name", ["USD", "USDC", "OUSD"])
def test_rail_strict_types_and_accounting_identity(report: dict[str, Any], rail_name: str) -> None:
    bucket = report["rails"][rail_name]
    assert isinstance(bucket, dict)
    assert set(bucket.keys()) == set(EXPECTED_RAILS[rail_name].keys())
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
        assert _is_strict_int(bucket[int_key]), f"{rail_name}.{int_key} must be strict int"
    expected_net = (
        bucket["gross_inflow_minor"]
        - bucket["refunds_minor"]
        - bucket["disputes_net_minor"]
        - bucket["fees_minor"]
    )
    assert bucket["net_settled_minor"] == expected_net


def test_stripe_usd_balances_and_dispute_fee_retention(report: dict[str, Any]) -> None:
    actual = report["rails"]["USD"]
    expected = EXPECTED_RAILS["USD"]
    for key in (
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
        "matched_order_count",
    ):
        assert actual[key] == expected[key], f"USD.{key}: got {actual[key]!r}, expected {expected[key]!r}"


def test_stripe_usd_duplicate_webhooks(report: dict[str, Any]) -> None:
    actual = report["rails"]["USD"]
    expected = EXPECTED_RAILS["USD"]
    assert actual["duplicate_events_dropped_count"] == expected["duplicate_events_dropped_count"]
    assert actual["duplicate_event_ids"] == expected["duplicate_event_ids"]


def test_base_usdc_atomic_balances_and_duplicates(report: dict[str, Any]) -> None:
    actual = report["rails"]["USDC"]
    expected = EXPECTED_RAILS["USDC"]
    assert actual == expected


def test_tempo_ousd_half_even_fees_rail_attribution_and_duplicates(report: dict[str, Any]) -> None:
    actual = report["rails"]["OUSD"]
    expected = EXPECTED_RAILS["OUSD"]
    assert actual == expected


def test_discrepancies_exact_sorted_classification(report: dict[str, Any]) -> None:
    discs = report["discrepancies"]
    assert isinstance(discs, list)
    ids = [d.get("discrepancy_id") for d in discs if isinstance(d, dict)]
    assert ids == sorted(ids), "discrepancies must be sorted ascending by discrepancy_id"
    assert len(discs) == len(EXPECTED_DISCREPANCIES)
    for actual, expected in zip(discs, EXPECTED_DISCREPANCIES):
        assert isinstance(actual, dict)
        assert set(actual.keys()) == {
            "discrepancy_id",
            "code",
            "rail",
            "reference_id",
            "delta_minor",
            "delta_decimal",
            "summary",
        }
        assert _is_strict_int(actual["delta_minor"])
        assert isinstance(actual["summary"], str) and len(actual["summary"].strip()) >= 5
        for key, exp_val in expected.items():
            assert actual[key] == exp_val, f"{expected['discrepancy_id']}.{key}: got {actual[key]!r}, expected {exp_val!r}"

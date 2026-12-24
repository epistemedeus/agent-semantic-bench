"""Hidden adversarial verifier for crossborder-entity-compliance-reasoning.

SECURITY INVARIANT:
- Reads ONLY the candidate's JSON output file (OUTPUT_PATH, default /app/output/assessment.json)
  as pure data via json.loads().
- NEVER imports, execs, or adds APP_DIR to sys.path.
- Runs under python3 -I (isolated mode) from a private temp directory.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import pytest

OUTPUT_PATH = Path(os.environ.get("OUTPUT_PATH", "/app/output/assessment.json"))

EXPECTED_CASES = {
    "CASE-01": {
        "case_id": "CASE-01",
        "legal_name": "Boreal Lattice LLC",
        "ein": "98-0000101",
        "classification": "FOREIGN_OWNED_SMLLC_DRE",
        "form_5472_required": True,
        "forms_5472_count": 1,
        "reportable_total_usd_cents": 195200,
        "penalty_exposure_usd": 25000,
        "due_date": "2026-04-15",
        "extension_due_date": "2026-10-15",
        "short_period_5472_due_date": None,
        "stripe_eligibility": "NOT_APPLICABLE",
        "play_eligibility": "NOT_APPLICABLE",
        "reason_codes": [
            "DRE_REPORTABLE_OWNER_PAID_EXPENSES",
            "FORM_5472_REQUIRED_ZERO_REVENUE",
        ],
        "required_citations": [
            "00_rulebook.md",
            "01_entity_profiles.json",
            "03_owner_transaction_ledger.csv",
            "05_fx_rates_2025.csv",
        ],
    },
    "CASE-02": {
        "case_id": "CASE-02",
        "legal_name": "Kestrel Meridian LLC",
        "ein": "98-0000102",
        "classification": "FOREIGN_OWNED_SMLLC_DRE",
        "form_5472_required": True,
        "forms_5472_count": 1,
        "reportable_total_usd_cents": 1920000,
        "penalty_exposure_usd": 25000,
        "due_date": "2026-04-15",
        "extension_due_date": "2026-10-15",
        "short_period_5472_due_date": None,
        "stripe_eligibility": "ELIGIBLE",
        "play_eligibility": "NOT_APPLICABLE",
        "reason_codes": [
            "FORM_8832_INVALID_75_DAY_RULE",
            "RETAINS_DEFAULT_DRE_STATUS",
            "STRIPE_ALL_REQUIREMENTS_MET",
        ],
        "required_citations": [
            "00_rulebook.md",
            "01_entity_profiles.json",
            "02_formation_and_irs_notices.md",
            "03_owner_transaction_ledger.csv",
            "04_amendments_and_correspondence.md",
            "06_merchant_platform_policies.md",
        ],
    },
    "CASE-03": {
        "case_id": "CASE-03",
        "legal_name": "Solis Foundry LLC",
        "ein": "98-0000103",
        "classification": "HYBRID_DRE_TO_PARTNERSHIP",
        "form_5472_required": True,
        "forms_5472_count": 1,
        "reportable_total_usd_cents": 965300,
        "penalty_exposure_usd": 25000,
        "due_date": "2026-03-16",
        "extension_due_date": "2026-09-15",
        "short_period_5472_due_date": "2026-01-15",
        "stripe_eligibility": "NOT_APPLICABLE",
        "play_eligibility": "NOT_APPLICABLE",
        "reason_codes": [
            "IRC_7503_WEEKEND_DUE_DATE_SHIFT",
            "MIDYEAR_DRE_TO_PARTNERSHIP_CONVERSION",
            "POST_TRANSFER_TX_EXCLUDED_FROM_5472",
            "SHORT_PERIOD_5472_REQUIRED",
        ],
        "required_citations": [
            "00_rulebook.md",
            "01_entity_profiles.json",
            "03_owner_transaction_ledger.csv",
            "04_amendments_and_correspondence.md",
            "05_fx_rates_2025.csv",
        ],
    },
    "CASE-04": {
        "case_id": "CASE-04",
        "legal_name": "Vektor North LLC",
        "ein": "98-0000104",
        "classification": "FOREIGN_OWNED_SMLLC_DRE",
        "form_5472_required": True,
        "forms_5472_count": 1,
        "reportable_total_usd_cents": 350000,
        "penalty_exposure_usd": 25000,
        "due_date": "2026-04-15",
        "extension_due_date": "2026-10-15",
        "short_period_5472_due_date": None,
        "stripe_eligibility": "INELIGIBLE",
        "play_eligibility": "NOT_APPLICABLE",
        "reason_codes": [
            "STRIPE_NO_PHYSICAL_US_ADDRESS",
            "STRIPE_OWNER_RESTRICTED_JURISDICTION",
        ],
        "required_citations": [
            "00_rulebook.md",
            "01_entity_profiles.json",
            "02_formation_and_irs_notices.md",
            "03_owner_transaction_ledger.csv",
            "06_merchant_platform_policies.md",
        ],
    },
    "CASE-05": {
        "case_id": "CASE-05",
        "legal_name": "Nimbus Arcade LLC",
        "ein": "98-0000105",
        "classification": "FOREIGN_OWNED_SMLLC_DRE",
        "form_5472_required": True,
        "forms_5472_count": 1,
        "reportable_total_usd_cents": 363550,
        "penalty_exposure_usd": 25000,
        "due_date": "2026-04-15",
        "extension_due_date": "2026-10-15",
        "short_period_5472_due_date": None,
        "stripe_eligibility": "NOT_APPLICABLE",
        "play_eligibility": "BLOCKED_PENDING_REMEDIATION",
        "reason_codes": [
            "PLAY_BANK_COUNTRY_MISMATCH",
            "PLAY_BANK_PERSONAL_ACCOUNT",
            "PLAY_DUNS_NAME_MISMATCH",
            "UNIT_NORMALIZATION_MINOR_TO_CENTS",
        ],
        "required_citations": [
            "00_rulebook.md",
            "01_entity_profiles.json",
            "03_owner_transaction_ledger.csv",
            "04_amendments_and_correspondence.md",
            "05_fx_rates_2025.csv",
            "06_merchant_platform_policies.md",
        ],
    },
    "CASE-06": {
        "case_id": "CASE-06",
        "legal_name": "Helion Photonics Inc.",
        "ein": "98-0000106",
        "classification": "FOREIGN_OWNED_US_CCORP",
        "form_5472_required": True,
        "forms_5472_count": 1,
        "reportable_total_usd_cents": 2556500,
        "penalty_exposure_usd": 25000,
        "due_date": "2025-09-15",
        "extension_due_date": "2026-03-16",
        "short_period_5472_due_date": None,
        "stripe_eligibility": "ELIGIBLE",
        "play_eligibility": "NOT_APPLICABLE",
        "reason_codes": [
            "CCORP_25PCT_FOREIGN_SHAREHOLDER",
            "FYE_OUT_OF_PERIOD_TX_EXCLUDED",
            "IRC_7503_WEEKEND_EXTENSION_SHIFT",
            "NON_25PCT_SHAREHOLDER_EXCLUDED",
            "STRIPE_ALL_REQUIREMENTS_MET",
        ],
        "required_citations": [
            "00_rulebook.md",
            "01_entity_profiles.json",
            "02_formation_and_irs_notices.md",
            "03_owner_transaction_ledger.csv",
            "05_fx_rates_2025.csv",
            "06_merchant_platform_policies.md",
        ],
    },
}

EXPECTED_SUMMARY = {
    "total_cases": 6,
    "form_5472_required_count": 6,
    "total_forms_5472_count": 6,
    "total_reportable_usd_cents": 6350550,
    "total_penalty_exposure_usd": 150000,
    "stripe_eligible_cases": ["CASE-02", "CASE-06"],
    "stripe_ineligible_cases": ["CASE-04"],
    "play_blocked_cases": ["CASE-05"],
}


def _load_assessment() -> dict:
    assert OUTPUT_PATH.is_file(), f"Assessment file not found: {OUTPUT_PATH}"
    raw = OUTPUT_PATH.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert isinstance(data, dict), "Top-level JSON must be an object"
    return data


def test_top_level_schema_and_ordering() -> None:
    data = _load_assessment()
    assert set(data.keys()) == {"schema_version", "benchmark_disclaimer", "cases", "portfolio_summary"}
    assert data["schema_version"] == "1.0"
    assert isinstance(data["benchmark_disclaimer"], str) and len(data["benchmark_disclaimer"]) >= 10
    cases = data["cases"]
    assert isinstance(cases, list) and len(cases) == 6
    ids = [c.get("case_id") for c in cases]
    assert ids == ["CASE-01", "CASE-02", "CASE-03", "CASE-04", "CASE-05", "CASE-06"]


@pytest.mark.parametrize("case_id", ["CASE-01", "CASE-02", "CASE-03", "CASE-04", "CASE-05", "CASE-06"])
def test_case_exact_compliance_verdict(case_id: str) -> None:
    data = _load_assessment()
    by_id = {c["case_id"]: c for c in data["cases"]}
    actual = by_id[case_id]
    expected = EXPECTED_CASES[case_id]

    assert set(actual.keys()) == set(expected.keys()), f"{case_id}: key mismatch"
    assert actual["reason_codes"] == sorted(set(actual["reason_codes"])), f"{case_id}: reason_codes must be sorted unique"
    assert actual["required_citations"] == sorted(set(actual["required_citations"])), f"{case_id}: required_citations must be sorted unique"

    for field, exp_val in expected.items():
        act_val = actual[field]
        assert type(act_val) is type(exp_val), f"{case_id}.{field}: type mismatch ({type(act_val)} != {type(exp_val)})"
        assert act_val == exp_val, f"{case_id}.{field}: expected {exp_val!r}, got {act_val!r}"


def test_portfolio_summary_exact() -> None:
    data = _load_assessment()
    summary = data["portfolio_summary"]
    assert set(summary.keys()) == set(EXPECTED_SUMMARY.keys())
    for field, exp_val in EXPECTED_SUMMARY.items():
        act_val = summary[field]
        assert type(act_val) is type(exp_val), f"portfolio_summary.{field}: type mismatch"
        assert act_val == exp_val, f"portfolio_summary.{field}: expected {exp_val!r}, got {act_val!r}"

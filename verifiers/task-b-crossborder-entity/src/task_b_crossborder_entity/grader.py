"""Pure-data deterministic grader for Task B (Cross-Border Entity Compliance).

Reads candidate JSON strictly as data and computes exact all-or-nothing reward (1.0 or 0.0).
Never imports or executes any code from a candidate workspace.
"""
from __future__ import annotations

import csv
import datetime
import json
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

EXPECTED_CASES: dict[str, dict[str, Any]] = {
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

EXPECTED_SUMMARY: dict[str, Any] = {
    "total_cases": 6,
    "form_5472_required_count": 6,
    "total_forms_5472_count": 6,
    "total_reportable_usd_cents": 6350550,
    "total_penalty_exposure_usd": 150000,
    "stripe_eligible_cases": ["CASE-02", "CASE-06"],
    "stripe_ineligible_cases": ["CASE-04"],
    "play_blocked_cases": ["CASE-05"],
}


@dataclass(frozen=True)
class GradeResult:
    reward: float
    passed: bool
    failures: list[str] = field(default_factory=list)


def build_oracle_assessment() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "benchmark_disclaimer": "100% synthetic benchmark dataset for compliance reasoning; not legal or tax advice.",
        "cases": [json.loads(json.dumps(EXPECTED_CASES[cid])) for cid in sorted(EXPECTED_CASES)],
        "portfolio_summary": json.loads(json.dumps(EXPECTED_SUMMARY)),
    }


def build_shortcut_assessment() -> dict[str, Any]:
    """Plausible LLM shortcut output that passes validate_format.py but fails rule checks:
    - CASE-01: assumes $0 revenue means no Form 5472 required and $0 reportable.
    - CASE-03: ignores Oct 1 amendment email, keeps SMLLC with 2026-04-15 due date.
    - CASE-04: assumes US LLC + EIN + US bank means Stripe ELIGIBLE.
    """
    data = build_oracle_assessment()
    by_id = {c["case_id"]: c for c in data["cases"]}

    by_id["CASE-01"]["form_5472_required"] = False
    by_id["CASE-01"]["forms_5472_count"] = 0
    by_id["CASE-01"]["reportable_total_usd_cents"] = 0
    by_id["CASE-01"]["penalty_exposure_usd"] = 0
    by_id["CASE-01"]["reason_codes"] = ["ZERO_REVENUE_NO_FILING"]

    by_id["CASE-03"]["classification"] = "FOREIGN_OWNED_SMLLC_DRE"
    by_id["CASE-03"]["due_date"] = "2026-04-15"
    by_id["CASE-03"]["extension_due_date"] = "2026-10-15"
    by_id["CASE-03"]["short_period_5472_due_date"] = None
    by_id["CASE-03"]["reportable_total_usd_cents"] = 1465300

    by_id["CASE-04"]["stripe_eligibility"] = "ELIGIBLE"
    by_id["CASE-04"]["reason_codes"] = ["STRIPE_ALL_REQUIREMENTS_MET"]

    data["portfolio_summary"]["form_5472_required_count"] = 5
    data["portfolio_summary"]["total_forms_5472_count"] = 5
    data["portfolio_summary"]["total_penalty_exposure_usd"] = 125000
    data["portfolio_summary"]["stripe_eligible_cases"] = ["CASE-02", "CASE-04", "CASE-06"]
    data["portfolio_summary"]["stripe_ineligible_cases"] = []
    return data


def grade_assessment(data: Any) -> GradeResult:
    failures: list[str] = []
    if not isinstance(data, dict):
        return GradeResult(reward=0.0, passed=False, failures=["Top-level JSON must be an object"])

    expected_top = {"schema_version", "benchmark_disclaimer", "cases", "portfolio_summary"}
    if set(data.keys()) != expected_top:
        failures.append(f"Top-level keys mismatch: got {sorted(data.keys())}")
    if data.get("schema_version") != "1.0":
        failures.append(f"schema_version mismatch: got {data.get('schema_version')!r}")
    disc = data.get("benchmark_disclaimer")
    if not isinstance(disc, str) or len(disc) < 10:
        failures.append("benchmark_disclaimer missing or too short")

    cases = data.get("cases")
    expected_order = sorted(EXPECTED_CASES.keys())
    if not isinstance(cases, list) or len(cases) != len(expected_order):
        failures.append("cases must be a list of length 6")
    else:
        got_ids = [c.get("case_id") if isinstance(c, dict) else None for c in cases]
        if got_ids != expected_order:
            failures.append(f"cases order/ids mismatch: got {got_ids}")
        else:
            for item in cases:
                cid = item["case_id"]
                exp = EXPECTED_CASES[cid]
                if set(item.keys()) != set(exp.keys()):
                    failures.append(f"{cid}: keys mismatch")
                    continue
                for k, exp_v in exp.items():
                    act_v = item[k]
                    if type(act_v) is not type(exp_v) or act_v != exp_v:
                        failures.append(f"{cid}.{k}: expected {exp_v!r}, got {act_v!r}")

    summary = data.get("portfolio_summary")
    if not isinstance(summary, dict):
        failures.append("portfolio_summary must be an object")
    else:
        if set(summary.keys()) != set(EXPECTED_SUMMARY.keys()):
            failures.append("portfolio_summary keys mismatch")
        else:
            for k, exp_v in EXPECTED_SUMMARY.items():
                act_v = summary[k]
                if type(act_v) is not type(exp_v) or act_v != exp_v:
                    failures.append(f"portfolio_summary.{k}: expected {exp_v!r}, got {act_v!r}")

    passed = len(failures) == 0
    return GradeResult(reward=1.0 if passed else 0.0, passed=passed, failures=failures)


def grade_json_text(raw_text: str) -> GradeResult:
    try:
        data = json.loads(raw_text)
    except Exception as exc:
        return GradeResult(reward=0.0, passed=False, failures=[f"Invalid JSON: {exc}"])
    return grade_assessment(data)


def grade_file(path: str | Path) -> GradeResult:
    p = Path(path)
    if not p.is_file():
        return GradeResult(reward=0.0, passed=False, failures=[f"Missing output file: {p}"])
    return grade_json_text(p.read_text(encoding="utf-8"))

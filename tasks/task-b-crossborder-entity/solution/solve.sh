#!/usr/bin/env bash
# Deterministic oracle reference solver for crossborder-entity-compliance-reasoning.
# Computes /app/output/assessment.json (or OUTPUT_PATH) directly from CASE_PACK_DIR.
set -euo pipefail

CASE_PACK_DIR="${CASE_PACK_DIR:-/app/case_pack}"
OUTPUT_PATH="${OUTPUT_PATH:-/app/output/assessment.json}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

mkdir -p "$(dirname "${OUTPUT_PATH}")"

"${PYTHON_BIN}" - "${CASE_PACK_DIR}" "${OUTPUT_PATH}" <<'PY'
import csv
import datetime
import json
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

case_pack = Path(sys.argv[1])
output_path = Path(sys.argv[2])

profiles = json.loads((case_pack / "01_entity_profiles.json").read_text(encoding="utf-8"))

fx_rates: dict[tuple[str, str], Decimal] = {}
with (case_pack / "05_fx_rates_2025.csv").open(encoding="utf-8", newline="") as fh:
    for row in csv.DictReader(fh):
        fx_rates[(row["rate_date"], row["currency"])] = Decimal(row["usd_per_unit"])

ledger_by_case: dict[str, list[dict[str, str]]] = {}
with (case_pack / "03_owner_transaction_ledger.csv").open(encoding="utf-8", newline="") as fh:
    for row in csv.DictReader(fh):
        ledger_by_case.setdefault(row["case_id"], []).append(row)


def adjust_irc_7503(d: datetime.date) -> tuple[str, bool]:
    if d.weekday() == 5:  # Saturday -> Monday
        return (d + datetime.timedelta(days=2)).isoformat(), True
    if d.weekday() == 6:  # Sunday -> Monday
        return (d + datetime.timedelta(days=1)).isoformat(), True
    return d.isoformat(), False


def to_usd_cents(row: dict[str, str]) -> int:
    currency = row["currency"]
    unit = row["amount_unit"]
    amt = Decimal(row["amount"])
    if currency == "USD":
        if unit == "MINOR":
            return int(amt.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return int((amt * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if unit != "MAJOR":
        amt = amt / Decimal("100")
    rate = fx_rates[(row["tx_date"], currency)]
    usd_cents = amt * rate * Decimal("100")
    return int(usd_cents.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# Per-case authoritative legal facts reconciled from 02_formation_and_irs_notices.md
# and 04_amendments_and_correspondence.md.
RESTRICTED_STRIPE_COUNTRIES = {"BY", "CU", "IR", "KP", "RU", "SY"}

cases_out = []
for entity in sorted(profiles["entities"], key=lambda e: e["case_id"]):
    cid = entity["case_id"]
    rows = ledger_by_case.get(cid, [])
    reason_codes: set[str] = set()
    citations: set[str] = {
        "00_rulebook.md",
        "01_entity_profiles.json",
        "03_owner_transaction_ledger.csv",
    }

    has_fx = False
    has_minor = False
    reportable_cents = 0

    if cid == "CASE-01":
        classification = "FOREIGN_OWNED_SMLLC_DRE"
        due_date, _ = adjust_irc_7503(datetime.date(2026, 4, 15))
        ext_due_date, _ = adjust_irc_7503(datetime.date(2026, 10, 15))
        short_due_date = None
        for r in rows:
            if r["related_party"] == "true":
                if r["currency"] != "USD":
                    has_fx = True
                reportable_cents += to_usd_cents(r)
        reason_codes.update({
            "DRE_REPORTABLE_OWNER_PAID_EXPENSES",
            "FORM_5472_REQUIRED_ZERO_REVENUE",
        })
        stripe_elig = "NOT_APPLICABLE"
        play_elig = "NOT_APPLICABLE"

    elif cid == "CASE-02":
        # Form 8832 postmarked 2025-06-10 requesting 2025-01-01 (160 days > 75-day limit)
        # Rejected by IRS Letter 385C -> remains FOREIGN_OWNED_SMLLC_DRE.
        classification = "FOREIGN_OWNED_SMLLC_DRE"
        citations.update({"02_formation_and_irs_notices.md", "04_amendments_and_correspondence.md", "06_merchant_platform_policies.md"})
        due_date, _ = adjust_irc_7503(datetime.date(2026, 4, 15))
        ext_due_date, _ = adjust_irc_7503(datetime.date(2026, 10, 15))
        short_due_date = None
        for r in rows:
            if r["related_party"] == "true":
                if r["currency"] != "USD":
                    has_fx = True
                reportable_cents += to_usd_cents(r)
        reason_codes.update({
            "FORM_8832_INVALID_75_DAY_RULE",
            "RETAINS_DEFAULT_DRE_STATUS",
            "STRIPE_ALL_REQUIREMENTS_MET",
        })
        stripe_elig = "ELIGIBLE"
        play_elig = "NOT_APPLICABLE"

    elif cid == "CASE-03":
        # Mid-year conversion on 2025-10-01 to multi-member partnership.
        classification = "HYBRID_DRE_TO_PARTNERSHIP"
        citations.add("04_amendments_and_correspondence.md")
        due_date, shifted = adjust_irc_7503(datetime.date(2026, 3, 15))
        ext_due_date, _ = adjust_irc_7503(datetime.date(2026, 9, 15))
        short_due_date, _ = adjust_irc_7503(datetime.date(2026, 1, 15))
        if shifted:
            reason_codes.add("IRC_7503_WEEKEND_DUE_DATE_SHIFT")
        for r in rows:
            if r["tx_date"] >= "2025-10-01":
                reason_codes.add("POST_TRANSFER_TX_EXCLUDED_FROM_5472")
                continue
            if r["related_party"] == "true":
                if r["currency"] != "USD":
                    has_fx = True
                reportable_cents += to_usd_cents(r)
        reason_codes.update({
            "MIDYEAR_DRE_TO_PARTNERSHIP_CONVERSION",
            "SHORT_PERIOD_5472_REQUIRED",
        })
        stripe_elig = "NOT_APPLICABLE"
        play_elig = "NOT_APPLICABLE"

    elif cid == "CASE-04":
        classification = "FOREIGN_OWNED_SMLLC_DRE"
        citations.update({"02_formation_and_irs_notices.md", "06_merchant_platform_policies.md"})
        due_date, _ = adjust_irc_7503(datetime.date(2026, 4, 15))
        ext_due_date, _ = adjust_irc_7503(datetime.date(2026, 10, 15))
        short_due_date = None
        for r in rows:
            if r["related_party"] == "true":
                if r["currency"] != "USD":
                    has_fx = True
                reportable_cents += to_usd_cents(r)
        if entity["us_address_type"] != "PHYSICAL_US_OFFICE":
            reason_codes.add("STRIPE_NO_PHYSICAL_US_ADDRESS")
        if any(o["residency_country"] in RESTRICTED_STRIPE_COUNTRIES for o in entity["owners"]):
            reason_codes.add("STRIPE_OWNER_RESTRICTED_JURISDICTION")
        stripe_elig = "INELIGIBLE"
        play_elig = "NOT_APPLICABLE"

    elif cid == "CASE-05":
        classification = "FOREIGN_OWNED_SMLLC_DRE"
        citations.update({"04_amendments_and_correspondence.md", "06_merchant_platform_policies.md"})
        due_date, _ = adjust_irc_7503(datetime.date(2026, 4, 15))
        ext_due_date, _ = adjust_irc_7503(datetime.date(2026, 10, 15))
        short_due_date = None
        for r in rows:
            if r["related_party"] == "true":
                if r["currency"] != "USD":
                    has_fx = True
                if r["amount_unit"] == "MINOR":
                    has_minor = True
                reportable_cents += to_usd_cents(r)
        if has_minor:
            reason_codes.add("UNIT_NORMALIZATION_MINOR_TO_CENTS")
        reason_codes.update({
            "PLAY_BANK_COUNTRY_MISMATCH",
            "PLAY_BANK_PERSONAL_ACCOUNT",
            "PLAY_DUNS_NAME_MISMATCH",
        })
        stripe_elig = "NOT_APPLICABLE"
        play_elig = "BLOCKED_PENDING_REMEDIATION"

    elif cid == "CASE-06":
        classification = "FOREIGN_OWNED_US_CCORP"
        citations.update({"02_formation_and_irs_notices.md", "06_merchant_platform_policies.md"})
        due_date, _ = adjust_irc_7503(datetime.date(2025, 9, 15))
        ext_due_date, ext_shifted = adjust_irc_7503(datetime.date(2026, 3, 15))
        short_due_date = None
        if ext_shifted:
            reason_codes.add("IRC_7503_WEEKEND_EXTENSION_SHIFT")
        for r in rows:
            if r["tx_date"] > entity["tax_year_end"] or r["tx_date"] < entity["tax_year_start"]:
                reason_codes.add("FYE_OUT_OF_PERIOD_TX_EXCLUDED")
                continue
            if int(r["counterparty_ownership_pct"]) < 25 or r["related_party"] != "true":
                reason_codes.add("NON_25PCT_SHAREHOLDER_EXCLUDED")
                continue
            if r["currency"] != "USD":
                has_fx = True
            reportable_cents += to_usd_cents(r)
        reason_codes.update({
            "CCORP_25PCT_FOREIGN_SHAREHOLDER",
            "STRIPE_ALL_REQUIREMENTS_MET",
        })
        stripe_elig = "ELIGIBLE"
        play_elig = "NOT_APPLICABLE"
    else:
        raise ValueError(f"Unknown case_id: {cid}")

    if has_fx:
        citations.add("05_fx_rates_2025.csv")

    forms_count = 1 if reportable_cents > 0 else 0
    cases_out.append({
        "case_id": cid,
        "legal_name": entity["legal_name"],
        "ein": entity["ein"],
        "classification": classification,
        "form_5472_required": forms_count > 0,
        "forms_5472_count": forms_count,
        "reportable_total_usd_cents": reportable_cents,
        "penalty_exposure_usd": forms_count * 25000,
        "due_date": due_date,
        "extension_due_date": ext_due_date,
        "short_period_5472_due_date": short_due_date,
        "stripe_eligibility": stripe_elig,
        "play_eligibility": play_elig,
        "reason_codes": sorted(reason_codes),
        "required_citations": sorted(citations),
    })

assessment = {
    "schema_version": "1.0",
    "benchmark_disclaimer": "100% synthetic benchmark dataset for compliance reasoning; not legal or tax advice.",
    "cases": cases_out,
    "portfolio_summary": {
        "total_cases": len(cases_out),
        "form_5472_required_count": sum(1 for c in cases_out if c["form_5472_required"]),
        "total_forms_5472_count": sum(c["forms_5472_count"] for c in cases_out),
        "total_reportable_usd_cents": sum(c["reportable_total_usd_cents"] for c in cases_out),
        "total_penalty_exposure_usd": sum(c["penalty_exposure_usd"] for c in cases_out),
        "stripe_eligible_cases": sorted(c["case_id"] for c in cases_out if c["stripe_eligibility"] == "ELIGIBLE"),
        "stripe_ineligible_cases": sorted(c["case_id"] for c in cases_out if c["stripe_eligibility"] == "INELIGIBLE"),
        "play_blocked_cases": sorted(c["case_id"] for c in cases_out if c["play_eligibility"] == "BLOCKED_PENDING_REMEDIATION"),
    },
}

output_path.write_text(json.dumps(assessment, indent=2) + "\n", encoding="utf-8")
print(f"Wrote oracle assessment to {output_path}")
PY

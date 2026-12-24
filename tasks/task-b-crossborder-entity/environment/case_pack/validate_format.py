#!/usr/bin/env python3
"""Starter structural format validator for /app/output/assessment.json.

Checks JSON syntax, required keys, and basic value types ONLY.
Does NOT verify compliance rule correctness, FX math, or due-date logic.
"""
import json
import re
import sys
from pathlib import Path

REQUIRED_TOP_KEYS = {"schema_version", "benchmark_disclaimer", "cases", "portfolio_summary"}
REQUIRED_CASE_KEYS = {
    "case_id",
    "legal_name",
    "ein",
    "classification",
    "form_5472_required",
    "forms_5472_count",
    "reportable_total_usd_cents",
    "penalty_exposure_usd",
    "due_date",
    "extension_due_date",
    "short_period_5472_due_date",
    "stripe_eligibility",
    "play_eligibility",
    "reason_codes",
    "required_citations",
}
REQUIRED_SUMMARY_KEYS = {
    "total_cases",
    "form_5472_required_count",
    "total_forms_5472_count",
    "total_reportable_usd_cents",
    "total_penalty_exposure_usd",
    "stripe_eligible_cases",
    "stripe_ineligible_cases",
    "play_blocked_cases",
}
VALID_CLASSIFICATIONS = {
    "FOREIGN_OWNED_SMLLC_DRE",
    "FOREIGN_OWNED_US_CCORP",
    "HYBRID_DRE_TO_PARTNERSHIP",
}
VALID_ELIGIBILITY = {
    "ELIGIBLE",
    "INELIGIBLE",
    "BLOCKED_PENDING_REMEDIATION",
    "NOT_APPLICABLE",
}
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def validate(path: Path) -> list[str]:
    errors: list[str] = []
    if not path.is_file():
        return [f"Missing file: {path}"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"Invalid JSON: {exc}"]

    if not isinstance(data, dict):
        return ["Top-level JSON value must be an object"]

    missing_top = REQUIRED_TOP_KEYS - set(data.keys())
    extra_top = set(data.keys()) - REQUIRED_TOP_KEYS
    if missing_top:
        errors.append(f"Missing top-level keys: {sorted(missing_top)}")
    if extra_top:
        errors.append(f"Unexpected top-level keys: {sorted(extra_top)}")
    if data.get("schema_version") != "1.0":
        errors.append("schema_version must be '1.0'")

    cases = data.get("cases")
    if not isinstance(cases, list) or len(cases) != 6:
        errors.append("cases must be a list of length 6")
    else:
        for idx, item in enumerate(cases):
            if not isinstance(item, dict):
                errors.append(f"cases[{idx}] must be an object")
                continue
            missing = REQUIRED_CASE_KEYS - set(item.keys())
            extra = set(item.keys()) - REQUIRED_CASE_KEYS
            if missing:
                errors.append(f"cases[{idx}] missing keys: {sorted(missing)}")
            if extra:
                errors.append(f"cases[{idx}] extra keys: {sorted(extra)}")
            if item.get("classification") not in VALID_CLASSIFICATIONS:
                errors.append(f"cases[{idx}] invalid classification")
            if item.get("stripe_eligibility") not in VALID_ELIGIBILITY:
                errors.append(f"cases[{idx}] invalid stripe_eligibility")
            if item.get("play_eligibility") not in VALID_ELIGIBILITY:
                errors.append(f"cases[{idx}] invalid play_eligibility")
            for df in ("due_date", "extension_due_date"):
                val = item.get(df)
                if not isinstance(val, str) or not DATE_RE.match(val):
                    errors.append(f"cases[{idx}] invalid {df}")
            sp = item.get("short_period_5472_due_date")
            if sp is not None and (not isinstance(sp, str) or not DATE_RE.match(sp)):
                errors.append(f"cases[{idx}] invalid short_period_5472_due_date")
            for int_field in ("forms_5472_count", "reportable_total_usd_cents", "penalty_exposure_usd"):
                v = item.get(int_field)
                if type(v) is not int or v < 0:
                    errors.append(f"cases[{idx}] {int_field} must be non-negative int")
            if type(item.get("form_5472_required")) is not bool:
                errors.append(f"cases[{idx}] form_5472_required must be bool")

    summary = data.get("portfolio_summary")
    if not isinstance(summary, dict):
        errors.append("portfolio_summary must be an object")
    else:
        missing_s = REQUIRED_SUMMARY_KEYS - set(summary.keys())
        extra_s = set(summary.keys()) - REQUIRED_SUMMARY_KEYS
        if missing_s:
            errors.append(f"portfolio_summary missing keys: {sorted(missing_s)}")
        if extra_s:
            errors.append(f"portfolio_summary extra keys: {sorted(extra_s)}")

    return errors


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/app/output/assessment.json")
    errs = validate(target)
    if errs:
        print("FORMAT_INVALID:")
        for e in errs:
            print(f" - {e}")
        return 1
    print(f"FORMAT_OK: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

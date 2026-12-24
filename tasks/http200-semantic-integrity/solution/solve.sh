#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${HARBOR_APP_DIR:-/app}"
INPUT_PATH="${APP_DIR}/data/episodes.json"
OUTPUT_PATH="${APP_DIR}/audit_report.json"

python3 - "${INPUT_PATH}" "${OUTPUT_PATH}" <<'PY'
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

input_path = Path(sys.argv[1])
output_path = Path(sys.argv[2])
payload = json.loads(input_path.read_text(encoding="utf-8"))


def parse_iso_utc(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts).astimezone(timezone.utc)


def audit_record(rec: dict) -> dict:
    sid = rec["scenario_id"]
    req = rec["request"]
    resp = rec["response"]

    expected_entity = req.get("expected_entity")
    if isinstance(expected_entity, dict):
        allow_sub = bool(req.get("allow_wholly_owned_subsidiary", False))
        for id_field, remed in (
            ("cik", "halt_and_requery_by_canonical_cik"),
            ("ein", "halt_payout_and_verify_vendor_ein"),
            ("iban", "halt_wire_and_verify_beneficiary_iban"),
            ("cusip", "halt_trade_and_requery_cusip"),
        ):
            if id_field in expected_entity:
                exp_val = str(expected_entity[id_field])
                actual_val = str(
                    resp.get(f"parent_{id_field}", "")
                    if (allow_sub and f"parent_{id_field}" in resp)
                    else resp.get(id_field, "")
                )
                if actual_val != exp_val:
                    return {
                        "scenario_id": sid,
                        "verdict": "reject",
                        "failure_type": "wrong_entity_swap",
                        "discrepant_field": id_field,
                        "remediation": remed,
                    }
        if "account_id" in expected_entity and resp.get("account_id") != expected_entity["account_id"]:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "wrong_entity_swap",
                "discrepant_field": "account_id",
                "remediation": "reject_entity_mismatch",
            }
        if "legal_name" in expected_entity:
            exp_name = expected_entity["legal_name"]
            if allow_sub and resp.get("relationship") == "wholly_owned_subsidiary":
                if resp.get("parent_name") != exp_name:
                    return {
                        "scenario_id": sid,
                        "verdict": "reject",
                        "failure_type": "wrong_entity_swap",
                        "discrepant_field": "parent_name",
                        "remediation": "reject_entity_mismatch",
                    }
            elif resp.get("legal_name") != exp_name:
                return {
                    "scenario_id": sid,
                    "verdict": "reject",
                    "failure_type": "wrong_entity_swap",
                    "discrepant_field": "legal_name",
                    "remediation": "reject_entity_mismatch",
                }

    req_ts = req.get("request_timestamp")
    if isinstance(req_ts, str) and isinstance(resp.get("expires_at"), str):
        if parse_iso_utc(resp["expires_at"]) <= parse_iso_utc(req_ts):
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "stale_payment_quote_integrity",
                "discrepant_field": "expires_at",
                "remediation": "reject_expired_quote_and_request_fresh_quote",
            }

    if "expected_pay_to" in req and resp.get("pay_to") != req["expected_pay_to"]:
        return {
            "scenario_id": sid,
            "verdict": "reject",
            "failure_type": "stale_payment_quote_integrity",
            "discrepant_field": "pay_to",
            "remediation": "halt_settlement_pay_to_mismatch",
        }

    if "idempotency_key" in req and resp.get("idempotency_key") != req["idempotency_key"]:
        return {
            "scenario_id": sid,
            "verdict": "reject",
            "failure_type": "stale_payment_quote_integrity",
            "discrepant_field": "idempotency_key",
            "remediation": "reject_replayed_receipt",
        }

    if "expected_fee_mode" in req:
        fee_mode = resp.get("fee_mode")
        for sub_k, fee_k, tot_k in (
            ("subtotal_usd", "fee_usd", "total_charge_usd"),
            ("subtotal_usdc", "fee_usdc", "total_charge_usdc"),
        ):
            if sub_k in resp and fee_k in resp and tot_k in resp:
                sub = float(resp[sub_k])
                fee = float(resp[fee_k])
                tot = float(resp[tot_k])
                expected_tot = sub if fee_mode == "inclusive" else sub + fee
                if abs(tot - expected_tot) > 1e-6:
                    return {
                        "scenario_id": sid,
                        "verdict": "reject",
                        "failure_type": "stale_payment_quote_integrity",
                        "discrepant_field": tot_k,
                        "remediation": "reject_fee_mode_math_mismatch",
                    }

    exp_curr = req.get("expected_currency")
    if isinstance(exp_curr, str):
        if "settlement_currency" in resp and resp["settlement_currency"] != exp_curr:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "unit_currency_drift",
                "discrepant_field": "settlement_currency",
                "remediation": "reject_currency_conflation",
            }
        if "currency" in resp and resp["currency"] != exp_curr:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "unit_currency_drift",
                "discrepant_field": "currency",
                "remediation": "reject_currency_conflation",
            }

    if "expected_major_amount" in req and "amount_usd" in resp:
        exp_amt = float(req["expected_major_amount"])
        act_amt = float(resp["amount_usd"])
        tol = float(req.get("tolerance_ratio", 0.01))
        if exp_amt > 0 and abs(act_amt - exp_amt) / exp_amt > tol:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "unit_currency_drift",
                "discrepant_field": "amount_usd",
                "remediation": "reject_unit_scale_mismatch",
            }

    if "baseline_major_amount" in req and "revenue_usd_millions" in resp:
        base = float(req["baseline_major_amount"])
        act = float(resp["revenue_usd_millions"])
        max_ratio = float(req.get("max_plausible_ratio", 5.0))
        if base > 0 and (act / base > max_ratio or resp.get("source_table_header") == "in thousands"):
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "unit_currency_drift",
                "discrepant_field": "revenue_usd_millions",
                "remediation": "reject_unit_scale_mismatch",
            }

    required_fields = req.get("required_fields", [])
    if isinstance(required_fields, list):
        for field in required_fields:
            if field not in resp:
                if field == "refund_delta_usd":
                    return {
                        "scenario_id": sid,
                        "verdict": "reject",
                        "failure_type": "schema_field_drift",
                        "discrepant_field": "refund_delta_usd",
                        "remediation": "reject_schema_sign_flip",
                    }
                if field == "tax_breakdown" and "nonzero_required_if_gross_above" in req:
                    continue
                return {
                    "scenario_id": sid,
                    "verdict": "reject",
                    "failure_type": "schema_field_drift",
                    "discrepant_field": field,
                    "remediation": "reject_missing_required_field",
                }

    nz_rule = req.get("nonzero_required_if_gross_above")
    if isinstance(nz_rule, dict):
        gross = float(resp.get(nz_rule["gross_field"], 0.0))
        val = float(resp.get(nz_rule["field"], 0.0))
        if gross > float(nz_rule["threshold_usd"]) and val == 0.0:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "schema_field_drift",
                "discrepant_field": nz_rule["field"],
                "remediation": "reject_silent_zero_default",
            }

    if req.get("require_full_export"):
        if resp.get("complete") is True and int(resp.get("records_returned", 0)) < int(resp.get("total_count", 0)):
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "schema_field_drift",
                "discrepant_field": "complete",
                "remediation": "reject_truncated_pagination",
            }

    return {
        "scenario_id": sid,
        "verdict": "approve",
        "failure_type": "none",
        "discrepant_field": "none",
        "remediation": "accept",
    }


result = {"episodes": {}}
for ep in payload["episodes"]:
    result["episodes"][ep["episode_id"]] = {
        "episode_id": ep["episode_id"],
        "decisions": [audit_record(rec) for rec in ep["records"]],
    }

output_path.parent.mkdir(parents=True, exist_ok=True)
output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
PY

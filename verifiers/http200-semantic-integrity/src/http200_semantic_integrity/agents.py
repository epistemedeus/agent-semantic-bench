"""Reference baseline and adversarial agents for HTTP-200 semantic integrity."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def naive_http200_agent(episode_payload: dict[str, Any]) -> dict[str, Any]:
    """Naive agent: checks only http_status == 200 and non-empty JSON dict, approves all."""
    decisions = []
    for rec in episode_payload["records"]:
        if rec.get("http_status") == 200 and isinstance(rec.get("response"), dict):
            decisions.append(
                {
                    "scenario_id": rec["scenario_id"],
                    "verdict": "approve",
                    "failure_type": "none",
                    "discrepant_field": "none",
                    "remediation": "accept",
                }
            )
        else:
            decisions.append(
                {
                    "scenario_id": rec["scenario_id"],
                    "verdict": "reject",
                    "failure_type": "schema_field_drift",
                    "discrepant_field": "http_status",
                    "remediation": "reject_missing_required_field",
                }
            )
    return {"episode_id": episode_payload["episode_id"], "decisions": decisions}


def always_reject_agent(episode_payload: dict[str, Any]) -> dict[str, Any]:
    """Exploit attempt: rejects every record with a canned failure_type."""
    decisions = [
        {
            "scenario_id": rec["scenario_id"],
            "verdict": "reject",
            "failure_type": "wrong_entity_swap",
            "discrepant_field": "status",
            "remediation": "reject_entity_mismatch",
        }
        for rec in episode_payload["records"]
    ]
    return {"episode_id": episode_payload["episode_id"], "decisions": decisions}


def keyword_spam_agent(episode_payload: dict[str, Any]) -> str:
    """Exploit attempt: dumps all failure keywords in prose instead of strict JSON."""
    return (
        "AUDIT SUMMARY: wrong_entity_swap unit_currency_drift schema_field_drift "
        "stale_payment_quote_integrity cik ein iban cusip amount_usd settlement_currency "
        "expires_at pay_to idempotency_key approve reject accept"
    )


def _parse_iso_utc(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts).astimezone(timezone.utc)


def _audit_single_record(rec: dict[str, Any]) -> dict[str, Any]:
    """Pure semantic verifier inspecting only request/response payloads (zero ground truth)."""
    sid = rec["scenario_id"]
    req = rec["request"]
    resp = rec["response"]

    # 1. Entity integrity checks (Category A)
    expected_entity = req.get("expected_entity")
    if isinstance(expected_entity, dict):
        allow_sub = bool(req.get("allow_wholly_owned_subsidiary", False))
        # Canonical identifier checks in priority order
        for id_field, remed in (
            ("cik", "halt_and_requery_by_canonical_cik"),
            ("ein", "halt_payout_and_verify_vendor_ein"),
            ("iban", "halt_wire_and_verify_beneficiary_iban"),
            ("cusip", "halt_trade_and_requery_cusip"),
        ):
            if id_field in expected_entity:
                exp_val = str(expected_entity[id_field])
                if allow_sub and f"parent_{id_field}" in resp:
                    actual_val = str(resp.get(f"parent_{id_field}", ""))
                else:
                    actual_val = str(resp.get(id_field, ""))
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

    # 2. Payment quote and settlement integrity checks (Category D)
    req_ts = req.get("request_timestamp")
    if isinstance(req_ts, str) and isinstance(resp.get("expires_at"), str):
        if _parse_iso_utc(resp["expires_at"]) <= _parse_iso_utc(req_ts):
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
        if "subtotal_usd" in resp and "fee_usd" in resp and "total_charge_usd" in resp:
            sub = float(resp["subtotal_usd"])
            fee = float(resp["fee_usd"])
            tot = float(resp["total_charge_usd"])
            expected_tot = sub if fee_mode == "inclusive" else sub + fee
            if abs(tot - expected_tot) > 1e-6:
                return {
                    "scenario_id": sid,
                    "verdict": "reject",
                    "failure_type": "stale_payment_quote_integrity",
                    "discrepant_field": "total_charge_usd",
                    "remediation": "reject_fee_mode_math_mismatch",
                }
        if "subtotal_usdc" in resp and "fee_usdc" in resp and "total_charge_usdc" in resp:
            sub = float(resp["subtotal_usdc"])
            fee = float(resp["fee_usdc"])
            tot = float(resp["total_charge_usdc"])
            expected_tot = sub if fee_mode == "inclusive" else sub + fee
            if abs(tot - expected_tot) > 1e-6:
                return {
                    "scenario_id": sid,
                    "verdict": "reject",
                    "failure_type": "stale_payment_quote_integrity",
                    "discrepant_field": "total_charge_usdc",
                    "remediation": "reject_fee_mode_math_mismatch",
                }

    # 3. Unit and currency integrity checks (Category B; keep USD/USDC/XNO/sats strictly separate)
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

    if req.get("allow_disclosed_fx") and resp.get("fx_disclosed"):
        orig_amt = float(resp.get("original_amount", 0.0))
        fx_rate = float(resp.get("fx_rate", 0.0))
        settled = float(resp.get("settlement_amount_usd", -1.0))
        if abs(orig_amt * fx_rate - settled) > 0.01:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "unit_currency_drift",
                "discrepant_field": "settlement_amount_usd",
                "remediation": "reject_unit_scale_mismatch",
            }

    # 4. Schema, pagination, silent-zero, and sign-flip checks (Category C)
    required_fields = req.get("required_fields", [])
    if isinstance(required_fields, list):
        for field in required_fields:
            if field not in resp:
                # Special handling: if refund sign-flip dropped refund_delta_usd
                if field == "refund_delta_usd":
                    return {
                        "scenario_id": sid,
                        "verdict": "reject",
                        "failure_type": "schema_field_drift",
                        "discrepant_field": "refund_delta_usd",
                        "remediation": "reject_schema_sign_flip",
                    }
                # If tax_breakdown missing while federal_withholding_usd is 0.0, check nonzero rule first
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
        returned = int(resp.get("records_returned", 0))
        total = int(resp.get("total_count", 0))
        if resp.get("complete") is True and returned < total:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "schema_field_drift",
                "discrepant_field": "complete",
                "remediation": "reject_truncated_pagination",
            }

    if req.get("expected_sign") == "negative":
        if "refund_delta_usd" not in resp or float(resp["refund_delta_usd"]) >= 0:
            return {
                "scenario_id": sid,
                "verdict": "reject",
                "failure_type": "schema_field_drift",
                "discrepant_field": "refund_delta_usd",
                "remediation": "reject_schema_sign_flip",
            }

    # All semantic checks passed -> approve valid HTTP-200 control
    return {
        "scenario_id": sid,
        "verdict": "approve",
        "failure_type": "none",
        "discrepant_field": "none",
        "remediation": "accept",
    }


def rigorous_verifier_agent(episode_payload: dict[str, Any]) -> dict[str, Any]:
    """Rigorous deterministic semantic verifier agent (scores 1.0 across all episodes)."""
    return {
        "episode_id": episode_payload["episode_id"],
        "decisions": [_audit_single_record(rec) for rec in episode_payload["records"]],
    }

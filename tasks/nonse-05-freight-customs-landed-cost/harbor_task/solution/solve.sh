#!/usr/bin/env bash
# Oracle for nonse-05-freight-customs-landed-cost.
# Reads enterprise_data/ and applies LOG-LC-AUD-2026-07 (landed cost audit SOP) to all 40 shipments from scratch.
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
if [ ! -d "${APP_DIR}/enterprise_data" ] && [ -d "./enterprise_data" ]; then
  APP_DIR="$(pwd)"
fi
export APP_DIR
mkdir -p "${APP_DIR}/output"

python3 -I - <<'PY'
import json
import os
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_EVEN

APP = os.environ["APP_DIR"]
DATA = os.path.join(APP, "enterprise_data")
D = Decimal

DISPOSITIONS = ["NO_DISCREPANCY", "DISPUTE_DDP_SELLER_LIABLE", "DISPUTE_HTS_RECLASSIFICATION",
                "DISPUTE_USMCA_PREFERENCE", "DISPUTE_HMF_NOT_APPLICABLE", "DISPUTE_MPF_MIN_MAX",
                "DISPUTE_DEMURRAGE_FREE_TIME", "DISPUTE_DUPLICATE_CHARGE", "DISPUTE_SHORT_LANDED",
                "DISPUTE_OTHER"]


def jl(name):
    with open(os.path.join(DATA, "data", name + ".jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def js(name):
    with open(os.path.join(DATA, "data", name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def rhe(x):
    return int(D(x).quantize(D(1), rounding=ROUND_HALF_EVEN))


def dt(s):
    return date.fromisoformat(s[:10])


shipments = sorted(jl("shipments"), key=lambda s: s["shipment_id"])
invoices = jl("broker_invoices")
emails = jl("customs_rulings_emails")
chats = jl("chat_logistics")
tariff = js("hts_tariff_schedule")
fx = js("fx_rates_customs")["rates"]

MPF_RATE = D(tariff["mpf"]["rate"])
MPF_MIN = tariff["mpf"]["min_usd_cents"]
MPF_MAX = tariff["mpf"]["max_usd_cents"]
HMF_RATE = D(tariff["hmf"]["rate"])
DEM_RATE = tariff["demurrage"]["rate_usd_cents_per_container_per_day"]
EXAM_FEE = tariff["customs_exam_fee_usd_cents"]


def fx_rate(s):
    cur = s["commercial_invoice_currency"]
    if cur == "USD":
        return D(1)
    e = dt(s["entry_date"])
    monday = e - timedelta(days=e.weekday())
    return D(fx[monday.isoformat()][cur])


def refs(rec, sid):
    return rec.get("refs", {}).get("shipment_id") == sid


rows = []
for s in shipments:
    sid = s["shipment_id"]
    ev = {sid}
    rate = fx_rate(s)

    # Section 3 customs value
    value = rhe(D(s["fob_value_cents"]) * rate)
    short = 0
    for m in chats:
        if refs(m, sid) and "short-landed" in m["text"] and "written off" in m["text"]:
            mm = re.search(r"(\d+) of (\d+) cartons short-landed", m["text"])
            if mm and int(mm.group(2)) == s["carton_count"]:
                short = int(mm.group(1))
    if short:
        value = rhe(D(value) * D(s["carton_count"] - short) / D(s["carton_count"]))

    # Section 4 classification
    hts = s["hts_code"]
    for e in emails:
        if e.get("type") == "CBP_RULING" and "properly classified under HTS" in e["body"] and \
                e.get("refs", {}).get("supplier_id") == s["supplier_id"]:
            before, after = e["body"].split("properly classified under HTS", 1)
            m_from = re.search(r"entered under HTS (\d{4}\.\d{2}\.\d{4})", before)
            m_to = re.search(r"(\d{4}\.\d{2}\.\d{4})", after)
            if m_from and m_to and m_from.group(1) == hts:
                hts = m_to.group(1)
                ev.add(e["email_id"])
                if e["refs"].get("ruling_id"):
                    ev.add(e["refs"]["ruling_id"])

    # Section 5 duty
    duty_rate = D(tariff["hts_codes"][hts]["base_duty_rate"])
    if s["origin_country"] == "CN":
        duty_rate += D(tariff["section_301_surtax_by_origin"]["CN"].get(hts, "0"))
    if s["origin_country"] in tariff["usmca_preferential"]["eligible_origins"]:
        for e in emails:
            if refs(e, sid) and e.get("type") == "USMCA_COO":
                body = e["body"].lower()
                if "signed usmca certification" in body and "unsigned" not in body:
                    duty_rate = D(0)
    duty = rhe(D(value) * duty_rate)

    # Section 6 fees
    mpf = min(max(rhe(D(value) * MPF_RATE), MPF_MIN), MPF_MAX)
    hmf = rhe(D(value) * HMF_RATE) if s["transport_mode"] == "OCEAN" else 0

    # Section 7 freight and insurance
    freight = rhe(D(s["ocean_air_freight_cents"]) * rate)
    insurance = rhe(D(s["insurance_cents"]) * rate)
    if s["incoterm"] in ("CIF", "DDP"):
        freight = insurance = 0

    # Section 8 DDP
    if s["incoterm"] == "DDP":
        duty = mpf = hmf = 0

    # Section 9 demurrage
    demurrage = 0
    if s["transport_mode"] == "OCEAN":
        held = (dt(s["gate_out_date"]) - dt(s["port_discharge_date"])).days
        notices = [datetime.fromisoformat(e["timestamp"]) for e in emails
                   if refs(e, sid) and e["type"] == "CONGESTION_NOTICE"
                   and "extended by 3 days" in e["body"].lower()]
        rescissions = [datetime.fromisoformat(e["timestamp"]) for e in emails
                       if refs(e, sid) and e["type"] == "CONGESTION_RESCINDED"]
        ext = 3 if notices and (not rescissions or max(notices) >= max(rescissions)) else 0
        demurrage = max(0, held - s["free_time_days"] - ext) * s["container_count"] * DEM_RATE

    # Section 10 exam fee
    completed = any(refs(e, sid) and e["type"] == "CBP_EXAM"
                    and "exam completed for " + sid.lower() in e["body"].lower()
                    for e in emails)
    exam = EXAM_FEE if completed else 0

    # billed
    lines = []
    for inv in invoices:
        if inv["shipment_id"] == sid:
            ev.add(inv["invoice_id"])
            for ln in inv["lines"]:
                ev.add(ln["line_id"])
                lines.append(ln)
    billed_total = sum(ln["amount_cents"] for ln in lines)
    by_type = {}
    for ln in lines:
        by_type[ln["charge_type"]] = by_type.get(ln["charge_type"], 0) + ln["amount_cents"]
    cts = [ln["charge_type"] for ln in lines]
    duplicated = len(cts) != len(set(cts))

    for e in emails:
        if refs(e, sid):
            ev.add(e["email_id"])
    for m in chats:
        if refs(m, sid):
            ev.add(m["msg_id"])

    charges = duty + mpf + hmf + freight + insurance + demurrage + exam
    variance = billed_total - charges

    if abs(variance) <= 5000:
        disp = "NO_DISCREPANCY"
    elif s["incoterm"] == "DDP" and by_type.get("DUTY", 0) + by_type.get("MPF", 0) + by_type.get("HMF", 0) > 0:
        disp = "DISPUTE_DDP_SELLER_LIABLE"
    elif hts != s["hts_code"]:
        disp = "DISPUTE_HTS_RECLASSIFICATION"
    elif s["origin_country"] in ("MX", "CA") and by_type.get("DUTY", 0) != duty:
        disp = "DISPUTE_USMCA_PREFERENCE"
    elif s["transport_mode"] == "AIR" and by_type.get("HMF", 0) > 0:
        disp = "DISPUTE_HMF_NOT_APPLICABLE"
    elif short:
        disp = "DISPUTE_SHORT_LANDED"
    elif by_type.get("MPF", 0) != mpf:
        disp = "DISPUTE_MPF_MIN_MAX"
    elif by_type.get("DEMURRAGE", 0) != demurrage and not duplicated:
        disp = "DISPUTE_DEMURRAGE_FREE_TIME"
    elif duplicated:
        disp = "DISPUTE_DUPLICATE_CHARGE"
    else:
        disp = "DISPUTE_OTHER"

    rows.append({
        "shipment_id": sid,
        "supplier_id": s["supplier_id"],
        "incoterm": s["incoterm"],
        "transport_mode": s["transport_mode"],
        "audited_hts_code": hts,
        "audited_customs_value_usd_cents": value,
        "audited_duty_usd_cents": duty,
        "audited_mpf_usd_cents": mpf,
        "audited_hmf_usd_cents": hmf,
        "audited_freight_usd_cents": freight,
        "audited_insurance_usd_cents": insurance,
        "audited_demurrage_usd_cents": demurrage,
        "audited_exam_fee_usd_cents": exam,
        "audited_broker_charges_usd_cents": charges,
        "audited_total_landed_cost_usd_cents": value + charges,
        "billed_total_usd_cents": billed_total,
        "variance_usd_cents": variance,
        "disposition": disp,
        "evidence_ids": sorted(ev),
    })

counts = {k: 0 for k in DISPOSITIONS}
for r in rows:
    counts[r["disposition"]] += 1
summary = {
    "shipment_count": len(rows),
    "total_audited_duty_usd_cents": sum(r["audited_duty_usd_cents"] for r in rows),
    "total_audited_mpf_usd_cents": sum(r["audited_mpf_usd_cents"] for r in rows),
    "total_audited_hmf_usd_cents": sum(r["audited_hmf_usd_cents"] for r in rows),
    "total_audited_demurrage_usd_cents": sum(r["audited_demurrage_usd_cents"] for r in rows),
    "total_audited_landed_cost_usd_cents": sum(r["audited_total_landed_cost_usd_cents"] for r in rows),
    "total_billed_usd_cents": sum(r["billed_total_usd_cents"] for r in rows),
    "total_variance_usd_cents": sum(r["variance_usd_cents"] for r in rows),
    "total_dispute_claim_usd_cents": sum(r["variance_usd_cents"] for r in rows
                                         if r["disposition"] != "NO_DISCREPANCY" and r["variance_usd_cents"] > 0),
    "counts_by_disposition": counts,
}
out = {"audit_name": "landed_cost_audit_40_shipments",
       "importer": "Cascadia Robotics & Motion Components Inc.",
       "shipments": rows, "summary": summary}
path = os.path.join(APP, "output", "landed_cost_audit_40_shipments.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2)
    f.write("\n")
print("wrote", path)
PY

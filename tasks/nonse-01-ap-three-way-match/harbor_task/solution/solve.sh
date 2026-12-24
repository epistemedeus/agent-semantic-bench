#!/usr/bin/env bash
# Oracle for nonse-01-ap-three-way-match.
# Reads meridian_data/ and applies FIN-AP-3WM-2026-04 (AP three-way match SOP) from scratch.
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
if [ ! -d "${APP_DIR}/meridian_data" ] && [ -d "./meridian_data" ]; then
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
DATA = os.path.join(APP, "meridian_data")
REVIEW = date(2026, 11, 5)
CONTROLLER = "priya.raman@meridian-ind.example"
INTERNAL = "@meridian-ind.example"
DISPOSITIONS = ["APPROVE", "APPROVE_EARLY_PAY", "APPROVE_SHORT_PAY",
                "HOLD_PRICE_VARIANCE", "HOLD_FRAUD_REVIEW", "REJECT_DUPLICATE"]


def jl(name):
    with open(os.path.join(DATA, "data", name + ".jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def rhe(x):
    return int(Decimal(x).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


def norm_inv(s):
    s = re.sub(r"[^A-Z0-9]", "", s.upper())
    m = re.search(r"(\d)(REV|DUP|R|A)$", s)
    if m:
        s = s[: m.end(1)]
    return re.sub(r"\d+", lambda g: g.group(0).lstrip("0") or "0", s)


def domain(addr):
    return addr.split("@", 1)[1].lower().strip("> ")


def d(s):
    return date.fromisoformat(s[:10])


ledger = jl("ap_ar_ledger")
pos = {p["po_id"]: p for p in jl("purchase_orders")}
receipts = jl("receiving_logs")
emails = jl("emails")
chats = jl("chat_messages")
vendors = {v["vendor_id"]: v for v in jl("vendor_registry")}
with open(os.path.join(DATA, "policies", "fx_rates_oct_nov_2026.json"), encoding="utf-8") as f:
    fx = json.load(f)["rates"]

ap = [e for e in ledger if e["ledger_type"] == "AP_INVOICE"]
batch = sorted([e for e in ap if e["status"] in ("OPEN", "PENDING_APPROVAL")], key=lambda e: e["invoice_no"])


def etext(em):
    return em["subject"] + " " + em["body"]


def bank_change_emails(v):
    out = []
    for em in emails:
        if em["refs"].get("vendor_id") != v["vendor_id"] or em["from"].lower().endswith(INTERNAL):
            continue
        t = etext(em).lower()
        if "bank" in t and any(w in t for w in ("update", "change", "moved", "redirect", "new account")):
            if d(em["timestamp"]) <= REVIEW:
                out.append(em)
    return out


def verified_change(v, request):
    # SOP 8.3 applies to this request, not an earlier account on file.
    sent = datetime.fromisoformat(request["timestamp"])
    match = re.search(r"account ending (\d{4})\b", etext(request), re.I)
    last4 = match.group(1) if match else None
    changed = v.get("bank_last_changed_date")
    if (v.get("bank_verified_by") and changed and sent.date() <= d(changed) <= REVIEW
            and last4 and last4 == v["bank_account_last4"]):
        return True
    for m in chats:
        refs = m.get("refs", {})
        when = datetime.fromisoformat(m["timestamp"])
        if (m["channel"] not in ("#ap-ops", "#vendor-compliance")
                or refs.get("vendor_id") != v["vendor_id"] or when < sent or when.date() > REVIEW):
            continue
        linked = (refs.get("email_id") == request["email_id"] if refs.get("email_id")
                  else last4 and f"ending {last4}" in m["text"])
        if linked and m["text"].lower().startswith("callback verified:"):
            return True
    return False


def duplicates_of(inv):
    out = []
    for other in ap:
        if other["entry_id"] == inv["entry_id"] or other["counterparty_id"] != inv["counterparty_id"]:
            continue
        if (other["issue_date"], other["entry_id"]) >= (inv["issue_date"], inv["entry_id"]):
            continue
        gap = abs((d(inv["issue_date"]) - d(other["issue_date"])).days)
        if norm_inv(other["invoice_no"]) == norm_inv(inv["invoice_no"]) or (
                other["po_id"] == inv["po_id"] and other["total_cents"] == inv["total_cents"] and gap <= 14):
            out.append(other)
    return out


def valid_amendments(po):
    out = []
    for a in po.get("po_amendments", []):
        if a.get("approved_by") != CONTROLLER:
            continue
        if any(em["from"] == CONTROLLER and a["amendment_id"] in etext(em) for em in emails):
            out.append(a)
    return out


def carrier_claim(po, recs):
    if po["fob_terms"] != "FOB_ORIGIN":
        return False
    for em in emails:
        if po["po_id"] in json.dumps(em.get("refs", {})) and "carrier claim" in etext(em).lower():
            return True
    for r in recs:
        n = r.get("warehouse_notes", "").lower()
        if "carrier claim" in n and re.search(r"clm-\d+", n):
            return True
    return False


results = []
for inv in batch:
    po = pos[inv["po_id"]]
    v = vendors[inv["counterparty_id"]]
    recs = [r for r in receipts if r["po_id"] == po["po_id"]]
    po_lines = {l["sku"]: l for l in po["lines"]}
    cur = inv["currency"]
    rate = None if cur == "USD" else Decimal(fx[inv["issue_date"]][cur])

    def usd(x):
        return x if rate is None else rhe(Decimal(x) * rate)

    disp = None
    rationale = None

    # 1. Section 8 fraud hold
    if any(not verified_change(v, request) for request in bank_change_emails(v)):
        disp, rationale = "HOLD_FRAUD_REVIEW", "UNVERIFIED_BANK_CHANGE"

    # 2. Section 5 duplicates
    dups = duplicates_of(inv)
    if disp is None and dups:
        disp, rationale = "REJECT_DUPLICATE", "DUPLICATE_INVOICE"

    # 3. Section 3 price tolerance
    amended = {}
    vams = valid_amendments(po)
    for a in vams:
        for l in a["lines"]:
            amended[l["sku"]] = l["unit_price_cents"]
    price_fail = False
    used_amendment = False
    for l in inv["lines"]:
        base = amended.get(l["sku"], po_lines[l["sku"]]["unit_price_cents"])
        if l["sku"] in amended:
            used_amendment = True
        diff = l["unit_price_cents"] - base
        if diff > 0:
            ext = diff * l["qty"]
            if rate is not None:
                ext = rhe(Decimal(ext) * rate)
            pct_ok = Decimal(diff) / Decimal(base) <= Decimal("0.02")
            if not (pct_ok and ext <= 15000):
                price_fail = True
    if disp is None and price_fail:
        disp, rationale = "HOLD_PRICE_VARIANCE", "PRICE_TOLERANCE_EXCEEDED"

    # 4. Section 4 quantity
    claim = carrier_claim(po, recs)
    payable = {}
    short = False
    for l in inv["lines"]:
        sku = l["sku"]
        rec = sum(x["qty_received"] for r in recs for x in r["lines"] if x["sku"] == sku)
        dmg = sum(x["qty_damaged"] for r in recs for x in r["lines"] if x["sku"] == sku)
        rej = sum(x["qty_rejected"] for r in recs for x in r["lines"] if x["sku"] == sku)
        dd = 0 if claim else dmg
        payable[sku] = max(0, min(po_lines[sku]["qty"], rec - rej - dd))
        if l["qty"] > payable[sku]:
            short = True
    if short:
        merch = sum(min(l["qty"], payable[l["sku"]]) * l["unit_price_cents"] for l in inv["lines"])
        approved = merch + inv["freight_cents"] + inv["tax_cents"]
    else:
        merch = inv["subtotal_cents"]
        approved = inv["total_cents"]

    if disp is None:
        if short:
            disp, rationale = "APPROVE_SHORT_PAY", "SHORT_RECEIPT_OR_DAMAGE"
        elif used_amendment:
            disp, rationale = "APPROVE", "APPROVED_AMENDED_PO_PRICE"
        elif claim and any(x["qty_damaged"] for r in recs for x in r["lines"]):
            disp, rationale = "APPROVE", "APPROVED_FOB_ORIGIN_CARRIER_CLAIM"
        elif rate is not None:
            disp, rationale = "APPROVE", "APPROVED_FX_CONVERTED"
        else:
            disp, rationale = "APPROVE", "CLEAN_MATCH"

    # 6. Section 6 early-pay discount
    discount = 0
    if disp in ("APPROVE", "APPROVE_SHORT_PAY") and po["payment_terms"] == "2/10 Net 30" and recs:
        start = max([d(inv["issue_date"])] + [d(r["received_date"]) for r in recs])
        if REVIEW <= start + timedelta(days=10):
            discount = rhe(Decimal(usd(merch)) * Decimal("0.02"))
            disp, rationale = "APPROVE_EARLY_PAY", "EARLY_PAY_DISCOUNT_TAKEN"

    held = disp in ("HOLD_FRAUD_REVIEW", "REJECT_DUPLICATE", "HOLD_PRICE_VARIANCE")
    approved_usd = 0 if held else usd(approved)
    net = approved_usd - discount

    # evidence
    ev = {inv["entry_id"], po["po_id"]}
    ev.update(r["receipt_id"] for r in recs)
    for em in emails:
        r = em.get("refs", {})
        if r.get("invoice_no") == inv["invoice_no"] or r.get("po_id") == po["po_id"] or \
                r.get("vendor_id") == v["vendor_id"]:
            ev.add(em["email_id"])
            if r.get("claim_no"):
                ev.add(r["claim_no"])
    for m in chats:
        r = m.get("refs", {})
        if r.get("invoice_no") == inv["invoice_no"] or r.get("po_id") == po["po_id"] or \
                r.get("vendor_id") == v["vendor_id"]:
            ev.add(m["msg_id"])
    for r in recs:
        for c in re.findall(r"CLM-\d+", r.get("warehouse_notes", "")):
            ev.add(c)
    for a in po.get("po_amendments", []):
        ev.add(a["amendment_id"])
    for o in dups:
        ev.add(o["entry_id"])

    results.append({
        "invoice_no": inv["invoice_no"],
        "vendor_id": v["vendor_id"],
        "po_id": po["po_id"],
        "disposition": disp,
        "approved_amount_usd_cents": approved_usd,
        "early_pay_discount_usd_cents": discount,
        "net_payable_usd_cents": net,
        "evidence_ids": sorted(ev),
        "rationale_code": rationale,
    })

counts = {k: 0 for k in DISPOSITIONS}
for r in results:
    counts[r["disposition"]] += 1
summary = {
    "invoice_count": len(results),
    "total_approved_usd_cents": sum(r["approved_amount_usd_cents"] for r in results),
    "total_early_pay_discount_usd_cents": sum(r["early_pay_discount_usd_cents"] for r in results),
    "total_net_payable_usd_cents": sum(r["net_payable_usd_cents"] for r in results),
    "counts_by_disposition": counts,
}
out = {"batch_review_date": REVIEW.isoformat(), "invoices": results, "summary": summary}
path = os.path.join(APP, "output", "ap_batch_reconciliation_2026-11-05.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2)
    f.write("\n")
print("wrote", path)
PY

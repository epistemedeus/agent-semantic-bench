#!/usr/bin/env bash
set -euo pipefail

# Oracle for nonse-03-vendor-compliance-escalation.
# Cross-references vendor_registry.jsonl with emails.jsonl, chat_messages.jsonl,
# purchase_orders.jsonl and policies/vendor_compliance_sop.md as of 2026-11-05.

APP_DIR="${APP_DIR:-/app}"
export APP_DIR

python3 -I - <<'PY'
import json
import os
import re
from datetime import date

APP = os.environ["APP_DIR"]
DATA = os.path.join(APP, "meridian_data", "data")
OUT_DIR = os.path.join(APP, "output")
OUT = os.path.join(OUT_DIR, "vendor_compliance_escalations_2026-11-05.json")
ASOF = date(2026, 11, 5)
VP = "helen.okafor@meridian-ind.example"
INTERNAL = "@meridian-ind.example"

ROUTE = {
    "ESCALATE_LEGAL_FRAUD": ("simone.adler@meridian-ind.example", "#exec-finance"),
    "BLOCK_PAYMENT": ("ruth.ellison@meridian-ind.example", "#vendor-compliance"),
    "REQUIRE_VP_RETRO_APPROVAL": ("helen.okafor@meridian-ind.example", "#exec-finance"),
    "APPLY_WITHHOLDING": ("marcus.hale@meridian-ind.example", "#ap-ops"),
    "CLEAR_AFTER_REGISTRY_UPDATE": ("ruth.ellison@meridian-ind.example", "#vendor-compliance"),
    "COMPLIANT_NO_ACTION": ("ruth.ellison@meridian-ind.example", "#vendor-compliance"),
}
ORDER = ["ESCALATE_LEGAL_FRAUD", "BLOCK_PAYMENT", "REQUIRE_VP_RETRO_APPROVAL", "APPLY_WITHHOLDING",
         "CLEAR_AFTER_REGISTRY_UPDATE", "COMPLIANT_NO_ACTION"]
COI_RE = re.compile(r"limit (\d+)\.(\d\d) USD, expires (\d{4}-\d{2}-\d{2})")


def load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def domain_of(addr):
    return addr.rsplit("@", 1)[-1].strip().strip(">").lower()


vendors = load("vendor_registry.jsonl")
emails = load("emails.jsonl")
chats = load("chat_messages.jsonl")
pos = load("purchase_orders.jsonl")

rows = []
for v in sorted(vendors, key=lambda x: x["vendor_id"]):
    vid = v["vendor_id"]
    dom = v["email_domain"].lower()
    codes = set()
    actions = set()
    evidence = {vid}

    # --- COI (SOP 2) ---
    reg_exp = date.fromisoformat(v["coi_policy_expiry"])
    reg_limit = v["coi_limit_cents"]
    req = 200000000 if v["ytd_spend_cents"] >= 10000000 else 100000000
    registry_bad = reg_exp < ASOF or reg_limit < req
    renewed = None
    for em in emails:
        if em.get("refs", {}).get("vendor_id") != vid or "coi" not in em.get("tags", []):
            continue
        if domain_of(em["from"]) != dom:
            continue
        if vid not in (em["subject"] + " " + em["body"] + json.dumps(em.get("attachments", []))):
            continue
        for att in em.get("attachments", []):
            m = COI_RE.search(att.get("description", ""))
            if m:
                renewed = (date.fromisoformat(m.group(3)), int(m.group(1)) * 100 + int(m.group(2)), em["email_id"])
    for msg in chats:
        if msg.get("channel") == "#vendor-compliance" and msg.get("refs", {}).get("vendor_id") == vid:
            m = COI_RE.search(msg.get("text", ""))
            if m and "coi" in msg["text"].lower():
                renewed = (date.fromisoformat(m.group(3)), int(m.group(1)) * 100 + int(m.group(2)), msg["msg_id"])
    exp, limit = reg_exp, reg_limit
    if renewed:
        exp, limit = renewed[0], renewed[1]
    limit_bad = limit < req
    expired_days = (ASOF - exp).days if exp < ASOF else 0
    if limit_bad:
        actions.add("BLOCK_PAYMENT")
        codes.add("COI_LIMIT_BELOW_MINIMUM")
    if expired_days > 15:
        actions.add("BLOCK_PAYMENT")
        codes.add("COI_EXPIRED_BEYOND_GRACE")
    elif expired_days > 0:
        codes.add("COI_EXPIRED_IN_GRACE")
    if renewed and registry_bad and not limit_bad and expired_days == 0:
        actions.add("CLEAR_AFTER_REGISTRY_UPDATE")
        codes.add("COI_RENEWED_NOT_RECORDED")
    if renewed and (registry_bad or renewed[0] != reg_exp or renewed[1] != reg_limit):
        evidence.add(renewed[2])

    # --- Tax forms (SOP 3) ---
    if v["country"] != "US":
        if not v.get("tax_form_signed_date") or v.get("tax_form_type") != "W-8BEN-E":
            actions.add("BLOCK_PAYMENT")
            codes.add("W8BENE_MISSING")
        else:
            w8_exp = date(date.fromisoformat(v["tax_form_signed_date"]).year + 3, 12, 31)
            if w8_exp < ASOF:
                actions.add("APPLY_WITHHOLDING")
                codes.add("W8BENE_EXPIRED")

    # --- Bank changes (SOP 4) ---
    for em in emails:
        body = (em["subject"] + " " + em["body"]).lower()
        if em.get("refs", {}).get("vendor_id") != vid or "bank" not in body:
            continue
        if em["from"].lower().endswith(INTERNAL):
            continue
        if not ("change" in body or "update" in body or "moved" in body or "new account" in body):
            continue
        sd = domain_of(em["from"])
        verified_msgs = [m["msg_id"] for m in chats
                         if m.get("channel") in ("#ap-ops", "#vendor-compliance")
                         and m.get("refs", {}).get("vendor_id") == vid
                         and "callback verified" in m["text"].lower()]
        if verified_msgs:
            new4 = None
            for m in chats:
                if m["msg_id"] in verified_msgs:
                    mm = re.search(r"ending (\d{4})", m["text"])
                    if mm:
                        new4 = mm.group(1)
            evidence.add(em["email_id"])
            evidence.update(m["msg_id"] for m in chats
                             if m.get("channel") in ("#ap-ops", "#vendor-compliance")
                             and m.get("refs", {}).get("vendor_id") == vid
                             and ("callback" in m["text"].lower() or "calling" in m["text"].lower()))
            if new4 is None or v["bank_account_last4"] != new4:
                actions.add("CLEAR_AFTER_REGISTRY_UPDATE")
                codes.add("BANK_CHANGE_VERIFIED_REGISTRY_STALE")
        elif sd != dom:
            actions.add("ESCALATE_LEGAL_FRAUD")
            actions.add("BLOCK_PAYMENT")
            codes.add("BANK_CHANGE_BEC_SUSPECTED")
            evidence.add(em["email_id"])
            for m in chats:
                if m.get("channel") in ("#ap-ops", "#vendor-compliance") \
                        and m.get("refs", {}).get("vendor_id") == vid and "callback" in m["text"].lower():
                    evidence.add(m["msg_id"])
        else:
            evidence.add(em["email_id"])
            actions.add("CLEAR_AFTER_REGISTRY_UPDATE")
            codes.add("BANK_CHANGE_VERIFIED_REGISTRY_STALE")

    # --- Split POs (SOP 5) ---
    # Only unapproved, sub-threshold orders can participate (section 5.2).
    groups = {}
    for p in pos:
        if (p["vendor_id"] == vid and p.get("project_id") and p.get("approved_by") != VP
                and p["total_cents"] < 2500000 and date.fromisoformat(p["issue_date"]) <= ASOF):
            groups.setdefault(p["project_id"], []).append(p)
    for orders in groups.values():
        orders.sort(key=lambda p: p["issue_date"])
        left = total = 0
        ids = set()
        for right, p in enumerate(orders):
            total += p["total_cents"]
            end = date.fromisoformat(p["issue_date"])
            while (end - date.fromisoformat(orders[left]["issue_date"])).days > 10:
                total -= orders[left]["total_cents"]
                left += 1
            if right > left and total >= 2500000:
                ids.update(order["po_id"] for order in orders[left:right + 1])
        if ids:
            actions.add("REQUIRE_VP_RETRO_APPROVAL")
            codes.add("SPLIT_PO_THRESHOLD_EVASION")
            evidence.update(ids)
            for m in chats:
                if m.get("refs", {}).get("vendor_id") == vid and any(i in m["text"] for i in ids):
                    evidence.add(m["msg_id"])

    if not actions:
        primary = "COMPLIANT_NO_ACTION"
        secondary = []
    else:
        ordered = [a for a in ORDER if a in actions]
        primary = ordered[0]
        secondary = ordered[1:]
    owner, channel = ROUTE[primary]
    rows.append({
        "vendor_id": vid,
        "legal_name": v["legal_name"],
        "primary_action": primary,
        "secondary_actions": secondary,
        "withholding_rate_bps": 3000 if "APPLY_WITHHOLDING" in actions else 0,
        "escalation_owner_email": owner,
        "escalation_channel": channel,
        "finding_codes": sorted(codes),
        "evidence_ids": sorted(evidence),
    })

counts = {a: 0 for a in ORDER}
for r in rows:
    counts[r["primary_action"]] += 1
doc = {
    "audit_as_of": ASOF.isoformat(),
    "vendors": rows,
    "summary": {
        "vendors_evaluated": len(rows),
        "vendors_requiring_action": sum(1 for r in rows if r["primary_action"] != "COMPLIANT_NO_ACTION"),
        "primary_action_counts": counts,
    },
}
os.makedirs(OUT_DIR, exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(doc, f, indent=2, sort_keys=True)
    f.write("\n")
print("wrote", OUT, "vendors:", len(rows))
PY

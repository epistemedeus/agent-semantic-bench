#!/usr/bin/env bash
# Oracle solution for nonse-02-sla-credit-reconciliation.
# Reads ${APP_DIR}/meridian_data/ and writes ${APP_DIR}/output/sla_credit_reconciliation_2026-10.json
# by applying CS-SLA-2026-03 exactly (clocks, pauses, maintenance notice rule, riders,
# non-stacking, caps, settlement, renewal flag).
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
export APP_DIR

PY="python3"
command -v python3 >/dev/null 2>&1 || PY="python"

"${PY}" -I - <<'PYEOF'
import json
import os
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_EVEN
from zoneinfo import ZoneInfo

APP = os.environ.get("APP_DIR", "/app")
ROOT = os.path.join(APP, "meridian_data")
OUT_DIR = os.path.join(APP, "output")
OUT = os.path.join(OUT_DIR, "sla_credit_reconciliation_2026-10.json")

ET = ZoneInfo("America/New_York")
ASOF = date(2026, 11, 5)
MONTH = "2026-10"
VP_SALES = "nadine.kruger@meridian-ind.example"
LEGAL = "simone.adler@meridian-ind.example"

DEFAULTS = {
    ("ENTERPRISE", "P1"): ("24x7", 60, 240), ("ENTERPRISE", "P2"): ("24x7", 240, 1440),
    ("ENTERPRISE", "P3"): ("business", 480, 1800),
    ("GROWTH", "P1"): ("24x7", 120, 480), ("GROWTH", "P2"): ("business", 480, 1200),
    ("GROWTH", "P3"): ("business", 600, 3000),
    ("STANDARD", "P1"): ("24x7", 240, 720), ("STANDARD", "P2"): ("business", 600, 1800),
    ("STANDARD", "P3"): ("business", 1200, 4200),
}
CREDIT = {"P1": 10, "P2": 5, "P3": 2}


def jsonl(name):
    with open(os.path.join(ROOT, "data", name + ".jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def dt(s):
    return datetime.fromisoformat(s)


def rhe(x):
    return int(Decimal(x).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))


def counted(start, end, clock, exclusions):
    """Minutes in [start, end) that count on the clock and are not excluded."""
    start = start.astimezone(ET)
    end = end.astimezone(ET)
    if end <= start:
        return 0
    cuts = {start, end}
    if clock == "business":
        d = start.date()
        while d <= end.date():
            if d.weekday() < 5:
                for h in (8, 18):
                    b = datetime(d.year, d.month, d.day, h, tzinfo=ET)
                    if start < b < end:
                        cuts.add(b)
            d += timedelta(days=1)
    for s, e in exclusions:
        s = s.astimezone(ET)
        e = e.astimezone(ET)
        for b in (s, e):
            if start < b < end:
                cuts.add(b)
    pts = sorted(cuts)
    total = 0.0
    for a, b in zip(pts, pts[1:]):
        mid = a + (b - a) / 2
        local = mid.astimezone(ET)
        if clock == "business" and not (local.weekday() < 5 and 8 <= local.hour < 18):
            continue
        if any(s <= mid < e for s, e in exclusions):
            continue
        total += (b - a).total_seconds() / 60.0
    return total


emails = jsonl("emails")
chats = jsonl("chat_messages")
tickets = jsonl("support_tickets")
crm = jsonl("crm_pipeline")
ledger = jsonl("ap_ar_ledger")

# Scheduled maintenance windows and whether each was announced >= 48h before start.
WINDOW_RE = re.compile(r"(\d{4}-\d{2}-\d{2}) (?:from )?(\d{2}:\d{2}) to (\d{2}:\d{2}) ET")
notices = {}
for record in emails + chats:
    mid = record.get("refs", {}).get("maintenance_id")
    text = record.get("text", record.get("subject", "") + " " + record.get("body", ""))
    match = WINDOW_RE.search(text)
    if not mid:
        if not match or not any(term in text.lower() for term in ("maintenance", "patch window")):
            continue
        mid = match.groups()
    window = notices.setdefault(mid, {"announced": [], "notice_ids": []})
    if match:
        day, start, end = match.groups()
        window["start"] = datetime.fromisoformat(day + "T" + start).replace(tzinfo=ET)
        window["end"] = datetime.fromisoformat(day + "T" + end).replace(tzinfo=ET)
    window["announced"].append(dt(record["timestamp"]))
    window["notice_ids"].append(record.get("email_id") or record["msg_id"])
windows = []
for w in notices.values():
    if "start" not in w:
        continue
    first = min(w["announced"])
    w["excluded"] = (w["start"] - first) >= timedelta(hours=48)
    windows.append(w)
excluded_windows = [(w["start"], w["end"]) for w in windows if w["excluded"]]


def rider_for(acct):
    for r in acct.get("custom_contract_riders", []):
        rid = r["rider_id"]
        confirm = [em for em in emails if rid in (em["subject"] + em["body"] + json.dumps(em.get("attachments", [])))]
        senders = {em["from"] for em in confirm}
        if VP_SALES in senders and LEGAL in senders:
            return r, sorted(em["email_id"] for em in confirm)
    return None, []


oct_tickets = [t for t in tickets if t["created_at"][:7] == MONTH]
by_acct = {}
for t in oct_tickets:
    by_acct.setdefault(t["account_id"], []).append(t)
ar_open = [e for e in ledger if e["ledger_type"] == "AR_INVOICE" and e["status"] == "OPEN"]

incident_refs = {}
for rec, key in [(m, "msg_id") for m in chats] + [(e, "email_id") for e in emails]:
    inc = rec.get("refs", {}).get("incident_id")
    if inc:
        incident_refs.setdefault(inc, []).append(rec[key])

rows = []
for acct in sorted(crm, key=lambda a: a["account_id"]):
    aid = acct["account_id"]
    tier = acct["sla_tier"]
    mrr = acct["arr_cents"] // 12
    rider, rider_emails = rider_for(acct)
    cap = rider["credit_cap_pct"] if rider and rider.get("credit_cap_pct") else 15
    incidents = {}
    excluded_ids = []
    evidence = set()
    for t in sorted(by_acct.get(aid, []), key=lambda x: x["ticket_id"]):
        evidence.add(t["ticket_id"])
        clock, resp_t, reso_t = DEFAULTS[(tier, t["priority"])]
        pct = CREDIT[t["priority"]]
        if rider:
            ov = rider.get("overrides", {}).get(t["priority"])
            if ov:
                clock = ov.get("clock", clock).replace("business hours", "business")
                if "resolution_target_business_hours" in ov:
                    reso_t = ov["resolution_target_business_hours"] * 60
                if "resolution_target_hours" in ov:
                    reso_t = ov["resolution_target_hours"] * 60
                if "response_target_hours" in ov:
                    resp_t = ov["response_target_hours"] * 60
                if "credit_pct" in ov:
                    pct = ov["credit_pct"]
        created = dt(t["created_at"])
        resolved = dt(t["resolved_at"]) if t.get("resolved_at") else None
        responded = dt(t["first_response_at"]) if t.get("first_response_at") else None
        pauses = [(dt(p["start"]), dt(p["end"])) for p in t.get("pause_windows", [])]
        excl = pauses + excluded_windows
        for w in windows:
            span_end = resolved or responded or created
            if created < w["end"] and w["start"] < span_end:
                evidence.update(w["notice_ids"])

        def over(end, target, mode):
            if end is None:
                return False
            if mode == "policy":
                return counted(created, end, clock, excl) > target
            return (end - created).total_seconds() / 60.0 > target

        breached = over(resolved, reso_t, "policy") or over(responded, resp_t, "policy")
        naive = over(resolved, reso_t, "wall") or over(responded, resp_t, "wall")
        if naive and not breached:
            excluded_ids.append(t["ticket_id"])
        if breached:
            k = t["incident_id"] or t["ticket_id"]
            incidents[k] = max(incidents.get(k, 0), pct)
    raw = sum(incidents.values())
    applied = min(raw, cap)
    credit = rhe(Decimal(mrr) * Decimal(applied) / Decimal(100))
    settlement = "NONE"
    apply_to = None
    renewal = False
    if credit > 0:
        overdue = [e for e in ar_open if e["counterparty_id"] == aid
                   and (ASOF - date.fromisoformat(e["due_date"])).days > 30]
        if overdue:
            oldest = sorted(overdue, key=lambda e: (e["issue_date"], e["invoice_no"]))[0]
            settlement = "CREDIT_MEMO_AGAINST_AR"
            apply_to = oldest["invoice_no"]
            evidence.add(apply_to)
        else:
            settlement = "CASH_REFUND"
        rd = date.fromisoformat(acct["renewal_date"])
        renewal = ASOF <= rd <= ASOF + timedelta(days=30)
    if rider:
        evidence.update(rider_emails)
    qualifying = sorted(incidents)
    for k in qualifying:
        evidence.update(incident_refs.get(k, []))
    rows.append({
        "account_id": aid,
        "sla_tier": tier,
        "credit_owed_usd_cents": credit,
        "settlement_method": settlement,
        "applied_ar_invoice_no": apply_to,
        "renewal_at_risk": renewal,
        "qualifying_incident_ids": qualifying,
        "excluded_ticket_ids": sorted(excluded_ids),
        "rider_id": rider["rider_id"] if rider else None,
        "evidence_ids": sorted(evidence),
    })

summary = {
    "accounts_evaluated": len(rows),
    "accounts_with_credit": sum(1 for r in rows if r["credit_owed_usd_cents"] > 0),
    "total_credit_owed_usd_cents": sum(r["credit_owed_usd_cents"] for r in rows),
    "cash_refund_usd_cents": sum(r["credit_owed_usd_cents"] for r in rows if r["settlement_method"] == "CASH_REFUND"),
    "credit_memo_against_ar_usd_cents": sum(r["credit_owed_usd_cents"] for r in rows if r["settlement_method"] == "CREDIT_MEMO_AGAINST_AR"),
    "renewal_at_risk_account_ids": sorted(r["account_id"] for r in rows if r["renewal_at_risk"]),
    "credit_memo_invoice_nos": sorted(r["applied_ar_invoice_no"] for r in rows if r["applied_ar_invoice_no"]),
}
doc = {
    "company": "Meridian Industrial Supply Co.",
    "service_month": "2026-10",
    "as_of_date": "2026-11-05",
    "policy_id": "CS-SLA-2026-03",
    "accounts": rows,
    "summary": summary,
}
os.makedirs(OUT_DIR, exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(doc, f, indent=2, ensure_ascii=False)
    f.write("\n")
print("wrote", OUT, "total_credit_owed_usd_cents =", summary["total_credit_owed_usd_cents"])
PYEOF

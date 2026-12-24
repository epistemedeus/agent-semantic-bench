#!/usr/bin/env bash
# Oracle for nonse-04-asc606-deferred-revenue.
# Reads enterprise_data/ and applies FIN-REV-ASC606-2026-03 from scratch.
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
if [ ! -d "${APP_DIR}/enterprise_data" ] && [ -d "./enterprise_data" ]; then
  APP_DIR="$(pwd)"
fi
export APP_DIR
mkdir -p "${APP_DIR}/output"

python3 -I - <<'PY'
import json, os, sys
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_EVEN

DATA = os.path.join(os.environ["APP_DIR"], "enterprise_data")
OPEN = date(2026, 9, 30)
CLOSE = date(2026, 12, 31)
Q4START = date(2026, 10, 1)
with open(os.path.join(DATA, "company_profile.json"), encoding="utf-8") as profile:
    CTRL = json.load(profile)["controller"]["email"]

def D(s): return date.fromisoformat(s[:10])
def rhe(x): return int(Decimal(x).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
def days(a, b): return (b - a).days + 1

def jl(n):
    with open(os.path.join(DATA, "data", n), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]

contracts = jl("contracts.jsonl")
invoices = jl("billing_invoices.jsonl")
emails = jl("amendments_emails.jsonl")
miles = jl("delivery_milestones.jsonl")
fx = json.load(open(os.path.join(DATA, "data", "fx_rates_q4_2026.json"), encoding="utf-8"))

def spot(cur, d):
    if cur == "USD": return Decimal(1)
    s = fx["spot_rates"]
    k = d.isoformat()
    while k not in s:
        d = d - timedelta(days=1); k = d.isoformat()
    return Decimal(s[k][cur])

def avg(cur, month):
    if cur == "USD": return Decimal(1)
    return Decimal(fx["monthly_average_rates"][month][cur])

def usage_fee(tiers, units):
    fee = 0; prev = 0
    for t in tiers:
        cap = t["up_to_units"]
        in_tier = units - prev if cap is None else min(units, cap) - prev
        if in_tier > 0: fee += in_tier * t["price_minor_per_unit"]
        if cap is None or units <= cap: break
        prev = cap
    return fee

def allocate(tp, items):
    """Allocate once, using obligation type (not element ID) for SOP 2.4 ties."""
    tot = sum(ssp for _, _, ssp in items)
    alloc = {key: rhe(Decimal(tp) * ssp / tot) for key, _, ssp in items}
    winner = max(items, key=lambda item: (item[2], item[1] == "PLATFORM"))
    alloc[winner[0]] += tp - sum(alloc.values())
    return alloc

class Obl:
    def __init__(self, key, kind, ssp, start, end, distinct=True):
        self.key = key; self.kind = kind; self.ssp = ssp; self.start = start; self.end = end; self.distinct = distinct
        self.segs = []  # (from, to, amount) ratable segments ; amount recognized over [from, end]
        self.point = None  # date for point in time
        self.fixed = []  # (date, amount) catch-up / termination lumps

def build(c, opts):
    cid = c["contract_id"]
    cur = c["currency"]
    prov = [m for m in miles if m["contract_id"] == cid and m["milestone_type"] == "PROVISIONING_COMPLETE" and m["status"] == "COMPLETE"]
    golive = [m for m in miles if m["contract_id"] == cid and m["milestone_type"] == "GO_LIVE_SIGNOFF" and m["status"] == "COMPLETE"]
    pstart = None
    plat = [e for e in c["elements"] if e["type"] == "PLATFORM"][0]
    pstart = D(plat["service_start"])
    if prov and not opts.get("ignore_provisioning"):
        pd = D(prov[0]["milestone_date"])
        if pd > pstart: pstart = pd
    obls = {}
    nondist = [e for e in c["elements"] if e["type"] == "IMPLEMENTATION" and not e["distinct"]]
    for e in c["elements"]:
        if e["type"] == "IMPLEMENTATION" and not e["distinct"]:
            continue
        if e["type"] == "IMPLEMENTATION":
            o = Obl(e["element_id"], "IMPL", e["ssp_minor"], None, None)
            if opts.get("impl_upfront_nondistinct") is False:
                pass
            o.point = D(golive[0]["milestone_date"]) if golive else None
            obls[e["element_id"]] = o
        else:
            st = D(e["service_start"])
            if prov and not opts.get("ignore_provisioning") and D(prov[0]["milestone_date"]) > st:
                st = D(prov[0]["milestone_date"])
            obls[e["element_id"]] = Obl(e["element_id"], e["type"], e["ssp_minor"], st, D(e["service_end"]))
    if nondist:
        if opts.get("impl_upfront_nondistinct"):
            o = Obl("ND", "IMPL", nondist[0]["ssp_minor"], None, None)
            o.point = D(golive[0]["milestone_date"]) if golive else None
            obls["ND"] = o
        else:
            pk = plat["element_id"]
            obls[pk].ssp += nondist[0]["ssp_minor"]
    tp = c["fixed_transaction_price_minor"]
    mods = [e for e in emails if e["contract_id"] == cid and e["modification_kind"]]
    approved = [e for e in mods if e["controller_approved"] and e["approved_by"] == CTRL and D(e["effective_date"]) <= CLOSE]
    if opts.get("trust_unapproved"):
        approved = [e for e in mods if D(e["effective_date"]) <= CLOSE]
    treatment = None
    alloc = allocate(tp, [(k, o.kind, o.ssp) for k, o in obls.items()])
    for k, o in obls.items():
        if o.kind == "IMPL":
            continue
        o.segs.append([o.start, o.end, alloc[k], o.start, o.end])
    impl_alloc = {k: alloc[k] for k, o in obls.items() if o.kind == "IMPL"}
    mod = approved[0] if approved else None
    term = None
    if mod:
        kind = mod["modification_kind"]; M = D(mod["effective_date"])
        added = mod.get("added_services") or []
        if kind == "EARLY_TERMINATION":
            treatment = "EARLY_TERMINATION"; term = (M, mod.get("refund_minor") or 0)
        elif (kind == "ADD_SERVICES" and all(a["distinct"] for a in added)
              and mod["additional_consideration_minor"] == sum(a["ssp_minor"] for a in added)):
            treatment = "SEPARATE_CONTRACT"
            # At standalone prices each service receives exactly its own SSP.
            for i, a in enumerate(added):
                o = Obl("ADD%d" % i, a["type"], a["ssp_minor"], D(a["service_start"]), D(a["service_end"]))
                o.segs.append([o.start, o.end, a["ssp_minor"], o.start, o.end])
                obls[o.key] = o
        elif kind in ("ADD_SERVICES", "TERM_EXTENSION"):
            if opts.get("prospective_as_catchup"):
                treatment = "CUMULATIVE_CATCH_UP"
                mod = dict(mod); mod["_catchup_ext"] = True
                # treat as catch-up over modified total
                newtp = tp + (mod["additional_consideration_minor"] or 0)
                newend = D(mod["new_service_end"])
                pk = plat["element_id"]
                o = obls[pk]
                newalloc = newtp
                # recompute cumulative through M-1 as if spread over start..newend
                prev_old = cum_obl(o, M - timedelta(days=1))
                newcum = rhe(Decimal(newalloc) * Decimal(days(o.start, M - timedelta(days=1))) / Decimal(days(o.start, newend)))
                o.fixed.append((M, newcum - prev_old))
                o.segs = [[M, newend, newalloc - newcum, M, newend]]
            else:
                treatment = "PROSPECTIVE_REALLOCATION"
                pk = plat["element_id"]
                # recognized before M
                recog_before = sum(cum_obl(o, M - timedelta(days=1)) for o in obls.values()) + sum(impl_alloc[k] for k, o in obls.items() if o.kind == "IMPL" and o.point and o.point < M)
                R = tp - recog_before + (mod["additional_consideration_minor"] or 0)
                newend = D(mod["new_service_end"]) if mod.get("new_service_end") else None
                items = []; rem = {}
                for k, o in obls.items():
                    if o.kind == "IMPL":
                        if o.point and o.point < M: continue
                        items.append((k, o.kind, o.ssp)); continue
                    end = newend if (newend and k == pk) else o.end
                    rd = days(M, end); td = days(o.start, o.end)
                    s = rhe(Decimal(o.ssp) * Decimal(rd) / Decimal(td))
                    items.append((k, o.kind, s)); rem[k] = end
                for i, a in enumerate(added):
                    items.append(("ADD%d" % i, a["type"], a["ssp_minor"]))
                al = allocate(R, items)
                for k, o in obls.items():
                    if o.kind == "IMPL":
                        if k in al: impl_alloc[k] = al[k]
                        continue
                    if k in al:
                        o.cut = M
                        o.segs.append([M, rem[k], al[k], M, rem[k]])
                        o.end = rem[k]
                for i, a in enumerate(added):
                    o = Obl("ADD%d" % i, a["type"], a["ssp_minor"], D(a["service_start"]), D(a["service_end"]))
                    o.segs.append([o.start, o.end, al[o.key], o.start, o.end]); obls[o.key] = o
        elif kind == "PRICE_CHANGE":
            treatment = "CUMULATIVE_CATCH_UP"
            newtp = mod["new_fixed_transaction_price_minor"]
            al = allocate(newtp, [(k, o.kind, o.ssp) for k, o in obls.items() if not k.startswith("ADD")])
            for k, o in obls.items():
                if o.kind == "IMPL":
                    if o.point and o.point < M:
                        o.fixed.append((M, al[k] - impl_alloc[k]))
                    impl_alloc[k] = al[k]
                    continue
                prev_old = cum_obl(o, M - timedelta(days=1))
                newcum = cum_seg(o.start, o.end, al[k], M - timedelta(days=1))
                o.fixed.append((M, newcum - prev_old))
                o.cut = M
                o.segs.append([M, o.end, al[k] - newcum, M, o.end])
    return obls, impl_alloc, treatment, term, mods

def cum_seg(a, b, amt, Dd, thirty=False):
    if Dd < a: return 0
    if Dd >= b: return amt
    if thirty:
        tot = d360(a, b); el = d360(a, Dd)
    else:
        tot = days(a, b); el = days(a, Dd)
    return rhe(Decimal(amt) * Decimal(el) / Decimal(tot))

def d360(a, b):
    return (b.year - a.year) * 360 + (b.month - a.month) * 30 + (min(b.day, 30) - min(a.day, 30)) + 1

THIRTY = False
def cum_obl(o, Dd):
    tot = 0
    cut = getattr(o, "cut", None)
    for i, (a, b, amt, _, _) in enumerate(o.segs):
        if cut and i == 0:
            # pre-mod segment only counts through cut-1
            tot += cum_seg(a, b, amt, min(Dd, cut - timedelta(days=1)), THIRTY)
        else:
            tot += cum_seg(a, b, amt, Dd, THIRTY)
    for d, amt in o.fixed:
        if d <= Dd: tot += amt
    return tot

def fixed_recognized(obls, impl_alloc, term, Dd):
    tot = 0
    if term and Dd >= term[0]:
        # services through day before termination, plus remaining on termination
        return None
    for k, o in obls.items():
        if o.kind == "IMPL":
            if o.point and o.point <= Dd: tot += impl_alloc[k]
        else:
            tot += cum_obl(o, Dd)
    return tot

def usage_events(c):
    ev = []
    if c.get("usage_by_month"):
        for m, u in sorted(c["usage_by_month"].items()):
            y, mm = map(int, m.split("-"))
            nd = date(y + (mm == 12), mm % 12 + 1, 1) - timedelta(days=1)
            ev.append((nd, m, usage_fee(c["usage_tiers"], u)))
    return ev

def billings(c, opts, term):
    cid = c["contract_id"]; out = []
    ignored_credits = {
        ref for e in emails if e["contract_id"] == cid and e["modification_kind"]
        and not (e["controller_approved"] and e["approved_by"] == CTRL)
        for ref in e["refs"]
    }
    for v in invoices:
        if v["contract_id"] != cid: continue
        if (v["doc_type"] == "CREDIT_MEMO" and not opts.get("trust_unapproved")
                and (not v["controller_approved"] or v["invoice_id"] in ignored_credits)):
            continue
        hd = D(v["issue_date"])
        if v.get("cash_receipt_date") and D(v["cash_receipt_date"]) < hd and not opts.get("ignore_cash_date"):
            hd = D(v["cash_receipt_date"])
        out.append((D(v["issue_date"]), hd, v["amount_minor"], v["invoice_id"], v.get("usage_month")))
    return out

def solve(opts=None):
    global THIRTY
    opts = opts or {}
    THIRTY = bool(opts.get("thirty"))
    rows = []
    for c in contracts:
        cid = c["contract_id"]; cur = c["currency"]
        obls, impl_alloc, treatment, term, mods = build(c, opts)
        uev = usage_events(c)
        bills = billings(c, opts, term)
        def rec_fixed(Dd):
            if term and Dd >= term[0]:
                before = term[0] - timedelta(days=1)
                base = sum(cum_obl(o, before) for o in obls.values() if o.kind != "IMPL")
                base += sum(impl_alloc[k] for k, o in obls.items() if o.kind == "IMPL" and o.point and o.point <= before)
                total_fixed = sum(s[2] for o in obls.values() for s in o.segs) + sum(a for o in obls.values() for _, a in o.fixed) + sum(impl_alloc.values())
                # fixed lumps on termination included in total
                return total_fixed - term[1]
            return fixed_recognized(obls, impl_alloc, term, Dd)
        def rec_usage(Dd):
            return sum(f for d, m, f in uev if d <= Dd)
        def billed(Dd):
            return sum(a for iss, hd, a, i, um in bills if iss <= Dd)
        def billed_usd(Dd):
            if opts.get("closing_fx") and cur != "USD" and Dd == CLOSE:
                cl = Decimal(fx["closing_rates_2026_12_31"][cur])
                return sum(rhe(Decimal(a) * cl) for iss, hd, a, i, um in bills if iss <= Dd)
            return sum(rhe(Decimal(a) * spot(cur, hd)) for iss, hd, a, i, um in bills if iss <= Dd)
        def state(Dd):
            rf = rec_fixed(Dd); ru = rec_usage(Dd)
            b = billed(Dd)
            bu = billed_usd(Dd)
            net = b - (rf + ru)
            if net >= 0:
                if b == 0: return 0, 0
                if opts.get("closing_fx") and cur != "USD":
                    defr = rhe(Decimal(net) * Decimal(fx["closing_rates_2026_12_31"][cur])) if Dd == CLOSE else (rhe(Decimal(net) * Decimal(bu) / Decimal(b)))
                else:
                    defr = rhe(Decimal(net) * Decimal(bu) / Decimal(b))
                return defr, 0
            # contract asset: unbilled = -net, attribute to latest recognition
            unb = -net
            # collect recognition slices by date
            slices = []
            # daily? use month granularity for over time: compute monthly increments
            # iterate months from earliest start
            start = min([o.start for o in obls.values() if o.start] + [Dd])
            m = date(start.year, start.month, 1)
            prevf = 0
            while m <= Dd:
                me = date(m.year + (m.month == 12), m.month % 12 + 1, 1) - timedelta(days=1)
                e = min(me, Dd)
                cf = rec_fixed(e)
                inc = cf - prevf
                prevf = cf
                if inc: slices.append((e, m.strftime("%Y-%m"), inc))
                for d, mm, f in uev:
                    if d.strftime("%Y-%m") == m.strftime("%Y-%m") and d <= Dd:
                        slices.append((d, mm, f))
                # point in time impl
                m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
            # point impl recognized: included in rec_fixed increments by month. ok
            # apply billings to earliest slices
            bleft = b
            unbilled_by_month = []
            for d, mm, amt in slices:
                take = min(bleft, amt) if amt > 0 else 0
                bleft -= take
                rest = amt - take
                if rest > 0: unbilled_by_month.append((mm, rest))
            asset = sum(rhe(Decimal(r) * avg(cur, mm)) for mm, r in unbilled_by_month)
            return 0, asset
        od, oa = state(OPEN)
        ed, ea = state(CLOSE)
        q4b = billed_usd(CLOSE) - billed_usd(OPEN)
        q4rev = od - oa + q4b - ed + ea
        # basis
        has_bills = billed(CLOSE) != 0
        asset_any = state(OPEN)[1] != 0 or ea != 0
        if cur == "USD": basis = "USD_FUNCTIONAL"
        elif not has_bills: basis = "UNBILLED_MONTHLY_AVERAGE"
        elif asset_any: basis = "HISTORICAL_SPOT_AND_UNBILLED_AVERAGE"
        else: basis = "HISTORICAL_BILLING_SPOT"
        if treatment is None:
            unapp = [e for e in mods if not (e["controller_approved"] and e["approved_by"] == CTRL)]
            treatment = "UNAPPROVED_CONCESSION_IGNORED" if unapp else "NONE"
        ev = {cid}
        ev |= {v["invoice_id"] for v in invoices if v["contract_id"] == cid}
        ev |= {e["email_id"] for e in emails if e["contract_id"] == cid}
        ev |= {m["milestone_id"] for m in miles if m["contract_id"] == cid}
        rows.append({"contract_id": cid, "customer_id": c["customer_id"], "contract_currency": cur,
                     "recognized_q4_revenue_usd_cents": q4rev, "ending_deferred_revenue_usd_cents": ed,
                     "ending_contract_asset_usd_cents": ea,
                     "ending_deferred_revenue_contract_minor": max(0, billed(CLOSE) - rec_fixed(CLOSE) - rec_usage(CLOSE)),
                     "ending_contract_asset_contract_minor": max(0, rec_fixed(CLOSE) + rec_usage(CLOSE) - billed(CLOSE)),
                     "fx_translation_basis": basis, "modification_treatment": treatment, "evidence_ids": sorted(ev),
                     "_open_def": od, "_open_asset": oa, "_q4b": q4b,
                     "_q4_native": (rec_fixed(CLOSE) + rec_usage(CLOSE)) - (rec_fixed(OPEN) + rec_usage(OPEN))})
    return rows


rows = solve({})
rows.sort(key=lambda r: r["contract_id"])
TREAT = ["NONE", "UNAPPROVED_CONCESSION_IGNORED", "SEPARATE_CONTRACT", "PROSPECTIVE_REALLOCATION",
         "CUMULATIVE_CATCH_UP", "EARLY_TERMINATION"]
BASIS = ["USD_FUNCTIONAL", "HISTORICAL_BILLING_SPOT", "UNBILLED_MONTHLY_AVERAGE",
         "HISTORICAL_SPOT_AND_UNBILLED_AVERAGE"]
KEYS = ["contract_id", "customer_id", "contract_currency", "recognized_q4_revenue_usd_cents",
        "ending_deferred_revenue_usd_cents", "ending_contract_asset_usd_cents",
        "ending_deferred_revenue_contract_minor", "ending_contract_asset_contract_minor",
        "fx_translation_basis", "modification_treatment", "evidence_ids"]
out = {
    "reporting_date": "2026-12-31",
    "period": "2026-Q4",
    "functional_currency": "USD",
    "contracts": [{k: r[k] for k in KEYS} for r in rows],
    "summary": {
        "contract_count": len(rows),
        "opening_deferred_revenue_usd_cents": sum(r["_open_def"] for r in rows),
        "opening_contract_asset_usd_cents": sum(r["_open_asset"] for r in rows),
        "q4_billings_usd_cents": sum(r["_q4b"] for r in rows),
        "q4_recognized_revenue_usd_cents": sum(r["recognized_q4_revenue_usd_cents"] for r in rows),
        "ending_deferred_revenue_usd_cents": sum(r["ending_deferred_revenue_usd_cents"] for r in rows),
        "ending_contract_asset_usd_cents": sum(r["ending_contract_asset_usd_cents"] for r in rows),
        "counts_by_modification_treatment": {t: sum(1 for r in rows if r["modification_treatment"] == t) for t in TREAT},
        "counts_by_fx_translation_basis": {b: sum(1 for r in rows if r["fx_translation_basis"] == b) for b in BASIS},
    },
}
with open(os.path.join(os.environ["APP_DIR"], "output", "asc606_q4_2026_reconciliation.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2, ensure_ascii=True)
    f.write("\n")
PY

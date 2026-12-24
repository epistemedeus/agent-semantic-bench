#!/usr/bin/env bash
# Oracle for nonse-07-cloud-finops-ri-reconciliation.
# Reads enterprise_data/ and applies FIN-CLOUD-RECON-2026-11 from scratch.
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
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_EVEN
from fractions import Fraction

APP = os.environ["APP_DIR"]
DATA = os.path.join(APP, "enterprise_data")
NF = {"large": 4, "xlarge": 8, "2xlarge": 16, "4xlarge": 32}
SOP = "FIN-CLOUD-RECON-2026-11"


def jl(name):
    with open(os.path.join(DATA, "data", name), encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def rhe(x):
    x = Fraction(x)
    return int((Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


commitments = jl("commitments.jsonl")
usage = jl("hourly_usage_summary.jsonl")
invoices = jl("cloud_invoices.jsonl")
emails = {e["email_id"]: e for e in jl("finops_emails.jsonl")}
chat = {m["message_id"]: m for m in jl("chat_finops.jsonl")}

with open(os.path.join(DATA, "company_profile.json")) as stream:
    profile = json.load(stream)
CCS = [row["cost_center"] for row in profile["cost_centers"]]
start = datetime.fromisoformat(profile["period_start_utc"])
end = datetime.fromisoformat(profile["period_end_utc"])
days = [(start + timedelta(days=i)).date().isoformat() for i in range((end - start).days)]


def email_for(*phrases):
    return next(e for e in emails.values() if all(phrase in e["body"] for phrase in phrases))


def message_for(phrase):
    return next(m["message_id"] for m in chat.values() if phrase in m["text"])


# The TAM's effective instant, not its send date, splits the daily usage.
exchange = email_for("convertible Reserved Instance exchange", "After the exchange")
effective = datetime.fromisoformat(re.search(r"exchange is effective (\S+Z)", exchange["body"])[1])
assert effective.time() == datetime.min.time()
cut = effective.date().isoformat()
terms = re.search(
    r"After the exchange, (\S+) is (\d+) x ([\w-]+)\.(\w+) .*?recurring "
    r"([\d,]+) cents per hour plus ([\d,]+) cents per hour upfront", exchange["body"]
)
changed_id, quantity, family, size, recurring, upfront = terms.groups()
new_rate = sum(int(rate.replace(",", "")) for rate in (recurring, upfront))
edp_email = email_for("Enterprise Discount Program", "EDP discount")
discount = Fraction(int(re.search(r"EDP discount remains (\d+) percent", edp_email["body"])[1]), 100)
sharing = email_for("unutilized commitment cost", "sharing priority")["email_id"]

segs = {}
for c in commitments:
    cid = c["commitment_id"]
    eff = (c["hourly_recurring_cents"] or 0) + (c["upfront_amortized_hourly_cents"] or 0)
    if c["commitment_type"] in ("COMPUTE_SAVINGS_PLAN", "SPEND_CUD"):
        eff = c["commitment_hourly_cents"]
    base = dict(family=c["instance_family"], size=c["instance_size"], qty=c["quantity"], eff=eff)
    if cid == changed_id:
        segs[cid] = [dict(base, days={d for d in days if d < cut}),
                     dict(family=family, size=size, qty=int(quantity), eff=new_rate,
                          days={d for d in days if d >= cut})]
    else:
        segs[cid] = [dict(base, days=set(days))]

U = {u["usage_id"]: dict(u, rem=Fraction(u["instance_hours"])) for u in usage}
by_day = {}
for u in U.values():
    by_day.setdefault(u["date"], []).append(u)

consumed = {c["commitment_id"]: {} for c in commitments}
used_cap = {c["commitment_id"]: Fraction(0) for c in commitments}
capacity = {c["commitment_id"]: Fraction(0) for c in commitments}
cost = {c["commitment_id"]: 0 for c in commitments}
for c in commitments:
    cid = c["commitment_id"]
    for s in segs[cid]:
        h = 24 * len(s["days"])
        cost[cid] += s["eff"] * h
        if c["commitment_type"] in ("COMPUTE_SAVINGS_PLAN", "SPEND_CUD"):
            capacity[cid] += c["commitment_hourly_cents"] * h
        elif c["scope"] == "ZONAL":
            capacity[cid] += s["qty"] * h
        else:
            capacity[cid] += s["qty"] * NF[s["size"]] * h


def eligible(c, s, u):
    if u["provider"] != c["provider"] or u["region"] != c["region"]:
        return False
    if u["instance_family"] != s["family"]:
        return False
    if u["operating_system"] != c["operating_system"]:
        return False
    if u["tenancy"] != c["tenancy"]:
        return False
    if c["scope"] == "ZONAL":
        if u["availability_zone"] != c["availability_zone"] or u["instance_size"] != s["size"]:
            return False
    if not c["shared"] and u["cost_center"] != c["owning_cost_center"]:
        return False
    return True


ri = [c for c in commitments if c["commitment_type"] in ("STANDARD_RI", "CONVERTIBLE_RI", "RESOURCE_CUD")]
zonal = sorted([c for c in ri if c["scope"] == "ZONAL"], key=lambda c: c["commitment_id"])
regional = sorted([c for c in ri if c["scope"] != "ZONAL"], key=lambda c: c["commitment_id"])
spend = sorted([c for c in commitments if c["commitment_type"] in ("COMPUTE_SAVINGS_PLAN", "SPEND_CUD")],
               key=lambda c: c["commitment_id"])

for day in days:
    rows = sorted(by_day.get(day, []), key=lambda u: u["usage_id"])
    for c in zonal + regional:
        cid = c["commitment_id"]
        for s in segs[cid]:
            if day not in s["days"]:
                continue
            ze = c["scope"] == "ZONAL"
            cap = Fraction(s["qty"] * 24) if ze else Fraction(s["qty"] * NF[s["size"]] * 24)
            owner = c["owning_cost_center"]
            elig = [u for u in rows if eligible(c, s, u) and u["rem"] > 0]
            order = [u for u in elig if u["cost_center"] == owner]
            if c["shared"]:
                for cc in CCS:
                    if cc != owner:
                        order += [u for u in elig if u["cost_center"] == cc]
            for u in order:
                if cap <= 0:
                    break
                per = Fraction(1) if ze else Fraction(NF[u["instance_size"]])
                take = min(u["rem"], cap / per)
                if take <= 0:
                    continue
                u["rem"] -= take
                cap -= take * per
                used_cap[cid] += take * per
                consumed[cid][u["cost_center"]] = consumed[cid].get(u["cost_center"], Fraction(0)) + take * per
    for c in spend:
        cid = c["commitment_id"]
        rk = "savings_plan_hourly_cents" if c["provider"] == "AWS" else "cud_hourly_cents"
        elig = [u for u in rows if u["provider"] == c["provider"] and u["rem"] > 0]
        elig.sort(key=lambda u: (-Fraction(u["on_demand_hourly_cents"] - u[rk], u["on_demand_hourly_cents"]), u["usage_id"]))
        budget = Fraction(c["commitment_hourly_cents"] * 24)
        for u in elig:
            if budget <= 0:
                break
            take = min(u["rem"], budget / u[rk])
            u["rem"] -= take
            budget -= take * u[rk]
            used_cap[cid] += take * u[rk]
            consumed[cid][u["cost_center"]] = consumed[cid].get(u["cost_center"], Fraction(0)) + take * u[rk]

def commitment_evidence(c):
    cid = c["commitment_id"]
    evidence = {SOP, cid}
    if c["shared"]:
        evidence.add(sharing)
    if cid == changed_id:
        evidence.add(exchange["email_id"])
    if c["scope"] == "ZONAL":
        evidence.add(message_for("zonal RIs are tied"))
    if c["operating_system"] == "Windows":
        evidence.add(message_for("Windows RI (" + cid + ")"))
    if c["scope"] == "REGIONAL" and c["tenancy"] == "default" and any(
        u["tenancy"] == "dedicated" and u["provider"] == c["provider"]
        and u["region"] == c["region"] and u["instance_family"] == c["instance_family"] for u in usage
    ):
        evidence.add(message_for("Dedicated tenancy instances"))
    return sorted(evidence)


def center_evidence(cc):
    evidence = {SOP, sharing, edp_email["email_id"]}
    evidence.update(line["invoice_line_id"] for line in invoices
                    if line["category"] == "MARKETPLACE" and line["cost_center"] == cc)
    if any(c["owning_cost_center"] == cc and c["commitment_id"] == changed_id for c in commitments):
        evidence.add(exchange["email_id"])
    return sorted(evidence)


shares = {cc: {"AWS": 0, "GCP": 0} for cc in CCS}
waste_by_cc = {cc: {"AWS": 0, "GCP": 0} for cc in CCS}
commits_out = []
for c in sorted(commitments, key=lambda c: c["commitment_id"]):
    cid = c["commitment_id"]
    C = cost[cid]
    util = rhe(Fraction(C) * used_cap[cid] / capacity[cid])
    waste = C - util
    ubps = rhe(used_cap[cid] * 10000 / capacity[cid])
    cons = consumed[cid]
    if used_cap[cid] > 0:
        sh = {cc: rhe(Fraction(util) * v / used_cap[cid]) for cc, v in cons.items()}
        resid = util - sum(sh.values())
        if resid:
            sh[sorted(cons, key=lambda cc: (-cons[cc], cc))[0]] += resid
        for cc, v in sh.items():
            shares[cc][c["provider"]] += v
    waste_by_cc[c["owning_cost_center"]][c["provider"]] += waste
    commits_out.append({
        "commitment_id": cid, "provider": c["provider"], "commitment_type": c["commitment_type"],
        "owning_cost_center": c["owning_cost_center"], "commitment_cost_usd_cents": C,
        "utilized_commitment_usd_cents": util, "unused_waste_usd_cents": waste, "utilization_bps": ubps,
        "evidence_ids": commitment_evidence(c),
    })

od = {cc: {"AWS": 0, "GCP": 0} for cc in CCS}
for u in U.values():
    if u["rem"] > 0:
        od[u["cost_center"]][u["provider"]] += rhe(u["rem"] * u["on_demand_hourly_cents"])
mk = {cc: 0 for cc in CCS}
for l in invoices:
    if l["category"] == "MARKETPLACE":
        mk[l["cost_center"]] += l["amount_cents"]

cc_out = []
for cc in CCS:
    cov = shares[cc]["AWS"] + shares[cc]["GCP"]
    ondm = od[cc]["AWS"] + od[cc]["GCP"]
    wst = waste_by_cc[cc]["AWS"] + waste_by_cc[cc]["GCP"]
    edp = rhe((shares[cc]["AWS"] + od[cc]["AWS"] + waste_by_cc[cc]["AWS"]) * discount)
    cc_out.append({"cost_center": cc, "commitment_covered_usd_cents": cov, "on_demand_usd_cents": ondm,
                   "unused_commitment_waste_usd_cents": wst, "marketplace_usd_cents": mk[cc],
                   "edp_discount_usd_cents": edp,
                   "net_chargeback_usd_cents": cov + ondm + wst + mk[cc] - edp,
                   "evidence_ids": center_evidence(cc)})

# Reconcile the invoice independently of cost-center chargebacks.
adj = []
first_party = [line for line in invoices
               if line["provider"] == "AWS" and line["category"].startswith("FIRST_PARTY")]
support = [line for line in first_party if line["category"] == "FIRST_PARTY_SUPPORT"]
if len(support) == 2 and support[0]["amount_cents"] == support[1]["amount_cents"]:
    notice = email_for("duplicate overcharge", support[1]["invoice_line_id"])
    adj.append({"provider": "AWS", "adjustment_type": "DUPLICATE_CHARGE",
                "amount_usd_cents": support[1]["amount_cents"],
                "evidence_ids": sorted([notice["email_id"]] + [s["invoice_line_id"] for s in support])})
    first_party.remove(support[1])

credits = [line for line in invoices if line["provider"] == "AWS" and line["category"] == "EDP_CREDIT"]
expected = rhe(sum(line["amount_cents"] for line in first_party) * discount)
difference = expected + sum(line["amount_cents"] for line in credits)
if difference:
    adj.append({"provider": "AWS", "adjustment_type": "EDP_BASE_ERROR",
                "amount_usd_cents": abs(difference),
                "evidence_ids": sorted([edp_email["email_id"]] + [l["invoice_line_id"] for l in credits])})

for line in invoices:
    if line["provider"] != "GCP" or line["category"] != "SLA_CREDIT":
        continue
    memo = email_for("approved SLA credit memo", line["invoice_id"])
    approved = re.search(r"approved SLA credit memo \S+ for ([\d,]+) cents", memo["body"])
    due = int(approved[1].replace(",", "")) + line["amount_cents"]
    if due > 0:
        adj.append({"provider": line["provider"], "adjustment_type": "UNAPPLIED_CREDIT_MEMO",
                    "amount_usd_cents": due,
                    "evidence_ids": sorted([line["invoice_line_id"], memo["email_id"]])})
for number, adjustment in enumerate(adj, 1):
    adjustment["adjustment_id"] = f"ADJ-{number:02d}"

tot_cost = sum(c["commitment_cost_usd_cents"] for c in commits_out)
tot_util = sum(c["utilized_commitment_usd_cents"] for c in commits_out)
summary = {
    "commitment_count": len(commits_out),
    "cost_center_count": len(cc_out),
    "total_commitment_cost_usd_cents": tot_cost,
    "total_utilized_commitment_usd_cents": tot_util,
    "total_unused_waste_usd_cents": sum(c["unused_waste_usd_cents"] for c in commits_out),
    "total_net_chargeback_usd_cents": sum(c["net_chargeback_usd_cents"] for c in cc_out),
    "total_marketplace_usd_cents": sum(c["marketplace_usd_cents"] for c in cc_out),
    "total_edp_discount_usd_cents": sum(c["edp_discount_usd_cents"] for c in cc_out),
    "total_invoice_adjustment_usd_cents": sum(a["amount_usd_cents"] for a in adj),
    "org_utilization_bps": rhe(Fraction(tot_util * 10000, tot_cost)),
}
out = {"period": profile["reconciliation_period"], "commitments": commits_out, "cost_centers": cc_out,
       "invoice_adjustments": adj, "summary": summary}
path = os.path.join(APP, "output", "finops_nov_2026_reconciliation.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2)
    f.write("\n")
print("wrote", path)
PY

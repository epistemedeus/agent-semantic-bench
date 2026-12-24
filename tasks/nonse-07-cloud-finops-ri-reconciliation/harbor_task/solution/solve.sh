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
from decimal import Decimal, ROUND_HALF_EVEN
from fractions import Fraction

APP = os.environ["APP_DIR"]
DATA = os.path.join(APP, "enterprise_data")
CCS = ["CC-CORE", "CC-ML", "CC-DATA", "CC-EDGE", "CC-SEC", "CC-SANDBOX"]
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

# Convertible RI exchange: parsed from the TAM confirmation email.
ex = emails["EML-FIN-003"]["body"]
assert "CMT-03" in ex and "2026-11-16T00:00:00Z" in ex
EXCH_DAY = 16
days = ["2026-11-%02d" % d for d in range(1, 31)]

segs = {}
for c in commitments:
    cid = c["commitment_id"]
    eff = (c["hourly_recurring_cents"] or 0) + (c["upfront_amortized_hourly_cents"] or 0)
    if c["commitment_type"] in ("COMPUTE_SAVINGS_PLAN", "SPEND_CUD"):
        eff = c["commitment_hourly_cents"]
    base = dict(family=c["instance_family"], size=c["instance_size"], qty=c["quantity"], eff=eff)
    if cid == "CMT-03":
        segs[cid] = [dict(base, days=set(days[:EXCH_DAY - 1])),
                     dict(base, family="c6i", size="2xlarge", qty=3, eff=41 + 11, days=set(days[EXCH_DAY - 1:]))]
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

EV_C = {
    "CMT-01": ["CMT-01", "EML-FIN-002", "MSG-FIN-001", "MSG-FIN-002", SOP],
    "CMT-02": ["CMT-02", "EML-FIN-002", "MSG-FIN-006", "MSG-FIN-008", SOP],
    "CMT-03": ["CMT-03", "EML-FIN-002", "EML-FIN-003", "MSG-FIN-005", SOP],
    "CMT-04": ["CMT-04", "MSG-FIN-003", "MSG-FIN-004", SOP],
    "CMT-05": ["CMT-05", "EML-FIN-002", SOP],
    "CMT-06": ["CMT-06", "EML-FIN-002", "MSG-FIN-007", "MSG-FIN-008", SOP],
    "CMT-07": ["CMT-07", SOP],
    "CMT-08": ["CMT-08", "EML-FIN-002", SOP],
    "CMT-09": ["CMT-09", "EML-FIN-002", SOP],
    "CMT-10": ["CMT-10", "EML-FIN-002", SOP],
    "CMT-11": ["CMT-11", "EML-FIN-002", SOP],
    "CMT-12": ["CMT-12", SOP],
    "CMT-13": ["CMT-13", SOP],
    "CMT-14": ["CMT-14", "EML-FIN-002", "MSG-FIN-008", SOP],
}
EV_CC = {
    "CC-CORE": ["EML-FIN-001", "EML-FIN-002", SOP],
    "CC-ML": ["EML-FIN-001", "EML-FIN-002", "EML-FIN-003", "MSG-FIN-001", "MSG-FIN-002", SOP],
    "CC-DATA": ["EML-FIN-001", "EML-FIN-002", "INV-AWS-08", SOP],
    "CC-EDGE": ["EML-FIN-001", "EML-FIN-002", SOP],
    "CC-SEC": ["EML-FIN-001", "EML-FIN-002", "INV-AWS-07", "MSG-FIN-003", "MSG-FIN-004", SOP],
    "CC-SANDBOX": ["EML-FIN-001", "EML-FIN-002", SOP],
}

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
        "evidence_ids": sorted(EV_C[cid]),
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
    edp = rhe(Fraction((shares[cc]["AWS"] + od[cc]["AWS"] + waste_by_cc[cc]["AWS"]) * 12, 100))
    cc_out.append({"cost_center": cc, "commitment_covered_usd_cents": cov, "on_demand_usd_cents": ondm,
                   "unused_commitment_waste_usd_cents": wst, "marketplace_usd_cents": mk[cc],
                   "edp_discount_usd_cents": edp,
                   "net_chargeback_usd_cents": cov + ondm + wst + mk[cc] - edp,
                   "evidence_ids": sorted(EV_CC[cc])})

# invoice adjustments
adj = []
sup = [l for l in invoices if l["category"] == "FIRST_PARTY_SUPPORT"]
if len(sup) == 2 and sup[0]["amount_cents"] == sup[1]["amount_cents"]:
    adj.append({"adjustment_id": "ADJ-01", "provider": "AWS", "adjustment_type": "DUPLICATE_CHARGE",
                "amount_usd_cents": sup[1]["amount_cents"],
                "evidence_ids": sorted([sup[0]["invoice_line_id"], sup[1]["invoice_line_id"], "EML-FIN-005"])})
memo = emails["EML-FIN-004"]["body"]
assert "CM-GCP-2026-1110" in memo and "18,450" in memo
gcp_sla = [l for l in invoices if l["category"] == "SLA_CREDIT"]
if gcp_sla and gcp_sla[0]["amount_cents"] == 0:
    adj.append({"adjustment_id": "ADJ-02", "provider": "GCP", "adjustment_type": "UNAPPLIED_CREDIT_MEMO",
                "amount_usd_cents": 18450,
                "evidence_ids": sorted([gcp_sla[0]["invoice_line_id"], "EML-FIN-004"])})
fp = sum(l["amount_cents"] for l in invoices if l["provider"] == "AWS" and l["category"].startswith("FIRST_PARTY"))
fp -= sup[1]["amount_cents"] if len(sup) == 2 else 0
exp_edp = rhe(Fraction(fp * 12, 100))
inv_edp = -sum(l["amount_cents"] for l in invoices if l["category"] == "EDP_CREDIT")
if exp_edp != inv_edp:
    adj.append({"adjustment_id": "ADJ-03", "provider": "AWS", "adjustment_type": "EDP_BASE_ERROR",
                "amount_usd_cents": abs(exp_edp - inv_edp), "evidence_ids": ["EML-FIN-001", "INV-AWS-09"]})
adj.sort(key=lambda a: a["adjustment_id"])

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
out = {"period": "2026-11", "commitments": commits_out, "cost_centers": cc_out,
       "invoice_adjustments": adj, "summary": summary}
path = os.path.join(APP, "output", "finops_nov_2026_reconciliation.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2)
    f.write("\n")
print("wrote", path)
PY

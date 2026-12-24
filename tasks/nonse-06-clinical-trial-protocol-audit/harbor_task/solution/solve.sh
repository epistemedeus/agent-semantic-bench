#!/usr/bin/env bash
# Oracle for nonse-06-clinical-trial-protocol-audit.
# Reads enterprise_data/ and applies CLIN-NRM204-AUD-2026-11 from scratch for all 8 sites.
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
from datetime import date, datetime, timedelta, timezone

APP = os.environ["APP_DIR"]
DATA = os.path.join(APP, "enterprise_data", "data")
AUDIT = date(2026, 11, 30)
GLOBAL_V3 = date(2026, 6, 15)
MM = "mm.laurent@vanguard-bio.example"
PROHIBITED = {"ketoconazole", "itraconazole", "rifampin", "clarithromycin", "carbamazepine", "st. john's wort"}
AUTH_ROLES = {"PI", "SUB_INVESTIGATOR", "DELEGATED_PHYSICIAN"}
TOL = {"Day 1": 0, "Day 14": 3, "Day 28": 3, "Day 56": 5}
SAE_CODES = {"SAE_LATE_REPORT", "SAE_NOT_REPORTED"}
SEVS = ["CRITICAL", "MAJOR", "MINOR"]
RATINGS = ["AUDIT_HOLD", "CAPA_REQUIRED", "COMPLIANT"]


def jl(name):
    with open(os.path.join(DATA, name + ".jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def d(s):
    return date.fromisoformat(s[:10])


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


sites = {s["site_id"]: s for s in jl("sites")}
subjects = jl("subjects_enrollment")
visits = jl("visit_logs")
saes = jl("sae_reports")
emails = jl("irb_cra_emails")
chats = jl("chat_clinical_ops")


def approvals(site_id):
    out = {}
    for a in sites[site_id]["irb_approvals"]:
        out[a["protocol_version"]] = d(a["approval_date"])
    return out


def version_in_effect(site_id, day):
    ap = approvals(site_id)
    if "v3.0" in ap and day >= ap["v3.0"]:
        return "v3.0"
    return "v2.0"


def emails_where(doc_type, **ref):
    out = []
    for e in emails:
        if e.get("doc_type") != doc_type:
            continue
        r = e.get("refs", {})
        if all((ref[k] in r.get(k, [])) if isinstance(r.get(k), list) else r.get(k) == ref[k] for k in ref):
            out.append(e)
    return out


def verified_outages():
    notices = {}
    for e in emails:
        if e.get("doc_type") == "SPONSOR_EDC_OUTAGE_NOTICE":
            r = e["refs"]
            notices[r["outage_id"]] = (ts(r["start"]), ts(r["end"]), e["email_id"])
    out = []
    for oid, (a, b, eid) in notices.items():
        for m in chats:
            r = m.get("refs", {})
            if m["channel"] == "#pharmacovigilance" and r.get("outage_id") == oid and "sponsor verification" in m["text"].lower():
                if ts(r["start"]) == a and ts(r["end"]) == b:
                    out.append((a, b, oid, eid, m["msg_id"]))
                    break
    return sorted(out)


OUTAGES = verified_outages()


def overlap_hours(a, b, windows):
    ivs = sorted([max(a, w[0]), min(b, w[1])] for w in windows if min(b, w[1]) > max(a, w[0]))
    merged = []
    for s, e in ivs:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    hit = [w for w in windows if min(b, w[1]) > max(a, w[0])]
    return sum((e - s).total_seconds() for s, e in merged) / 3600.0, hit


def suspension_periods(site_id):
    out = []
    for h in sites[site_id].get("status_history", []):
        if h.get("status") == "SUSPENDED":
            start = d(h["suspension_start"])
            end = d(h["reactivated_on"]) - timedelta(days=1) if h.get("reactivated_on") else date(9999, 12, 31)
            out.append((start, end))
    return out


deviations = []
waived = []


def add(site_id, subject_id, severity, code, evidence, visit_name=None, suffix=None):
    key = "%s|%s" % (subject_id, code)
    if visit_name:
        key += "|" + visit_name
    if suffix:
        key += "|" + suffix
    deviations.append({"site_id": site_id, "deviation_key": key, "subject_id": subject_id, "severity": severity,
                       "code": code, "visit_name": visit_name, "evidence_ids": sorted(set(evidence))})


rand_subjects = sorted([s for s in subjects if s.get("randomization_date")], key=lambda s: s["subject_id"])

for s in rand_subjects:
    sid, sub = s["site_id"], s["subject_id"]
    consent, screening, rand = d(s["consent_date"]), d(s["screening_date"]), d(s["randomization_date"])
    ap = approvals(sid)

    if consent > screening:
        add(sid, sub, "CRITICAL", "ICF_SIGNED_AFTER_SCREENING", [sub, sid])

    signed = s["icf_version_signed"]
    approved_by_consent = [v for v, ad in ap.items() if ad <= consent]
    latest = max(approved_by_consent) if approved_by_consent else None
    if signed not in approved_by_consent:
        ev = [sub, sid] + [e["email_id"] for e in emails_where("IRB_APPROVAL", site_id=sid, protocol_version=signed)]
        add(sid, sub, "MAJOR", "ICF_VERSION_NOT_APPROVED_AT_SITE", ev)
    elif latest is not None and signed < latest:
        ok = False
        grace = [e for e in emails_where("IRB_GRACE_MEMO") if sid in e["refs"].get("site_ids", [])]
        ev = [sub, sid]
        for g in grace:
            newv = g["refs"]["icf_version"]
            start = ap[newv]
            gd, rd = g["refs"]["grace_days"], g["refs"]["reconsent_due_days"]
            ev.append(g["email_id"])
            if newv == latest and start <= consent <= start + timedelta(days=gd - 1):
                if s.get("reconsent_date") and s.get("reconsent_icf_version") == newv and d(s["reconsent_date"]) <= start + timedelta(days=rd):
                    ok = True
        if not ok:
            add(sid, sub, "MAJOR", "ICF_SUPERSEDED_VERSION", ev)

    if s["consent_obtained_by_role"] not in AUTH_ROLES:
        add(sid, sub, "MAJOR", "ICF_OBTAINED_BY_UNAUTHORIZED_STAFF", [sub, sid])

    ver = version_in_effect(sid, screening)
    cutoff = 40 if ver == "v3.0" else 45
    if s["baseline_egfr"] < cutoff:
        ev = [sub, sid] + [e["email_id"] for e in emails_where("IRB_APPROVAL", site_id=sid)]
        add(sid, sub, "CRITICAL", "INCL_EGFR_BELOW_CUTOFF", ev)

    misses = []
    if 76 <= s["age"] <= 80:
        misses.append(("AGE", "INCL_AGE_MINOR_MISS"))
    elif s["age"] < 18 or s["age"] > 80:
        add(sid, sub, "CRITICAL", "INCL_AGE_OUT_OF_RANGE", [sub, sid])
    if 7 <= s["prior_washout_days"] <= 13:
        misses.append(("WASHOUT", "INCL_WASHOUT_MINOR_MISS"))
    elif s["prior_washout_days"] < 7:
        add(sid, sub, "CRITICAL", "INCL_WASHOUT_INSUFFICIENT", [sub, sid])

    for crit, code in misses:
        wid = s.get("protocol_waiver_id")
        valid = False
        ev = [sub, sid]
        if wid:
            ev.append(wid)
            reqs_all = emails_where("WAIVER_REQUEST", waiver_id=wid)
            reqs = [e for e in reqs_all if d(e["timestamp"]) < rand
                    and e["refs"].get("site_id") == sid and e["refs"].get("subject_id") == sub
                    and e["refs"].get("criterion") == crit
                    and e["from"].endswith("@" + sid.lower() + "-research.example")]
            decs = sorted(emails_where("WAIVER_DECISION", waiver_id=wid), key=lambda e: ts(e["timestamp"]))
            ev += [e["email_id"] for e in reqs_all] + [e["email_id"] for e in decs]
            appr = [e for e in decs if e["refs"].get("decision") == "APPROVED" and e["from"] == MM
                    and d(e["timestamp"]) < rand and e["refs"].get("subject_id") == sub and e["refs"].get("criterion") == crit]
            valid = bool(reqs) and any(
                not any(e["refs"].get("decision") == "RESCINDED" and ts(e["timestamp"]) > ts(a["timestamp"])
                        for e in decs) for a in appr
            )
        if valid:
            waived.append({"waiver_id": wid, "subject_id": sub, "site_id": sid, "criterion": crit,
                           "excused_code": code, "evidence_ids": sorted(set(ev))})
        else:
            add(sid, sub, "MAJOR", code, ev)

    for a, b in suspension_periods(sid):
        if a <= rand <= b:
            ev = [sub, sid] + [e["email_id"] for e in emails if e["refs"].get("site_id") == sid
                               and e.get("doc_type") in ("IRB_SUSPENSION", "IRB_REINSTATEMENT")]
            add(sid, sub, "CRITICAL", "RANDOMIZED_DURING_SITE_SUSPENSION", ev)

for sid, site in sites.items():
    rs = sorted([s for s in rand_subjects if s["site_id"] == sid], key=lambda s: (s["randomization_date"], s["subject_id"]))
    for i, s in enumerate(rs, 1):
        if i > site["enrollment_cap"]:
            add(sid, s["subject_id"], "MAJOR", "ENROLLMENT_OVER_CAP", [s["subject_id"], sid])

SUB = {s["subject_id"]: s for s in rand_subjects}
prohibited_hits = {}
for v in visits:
    s = SUB.get(v["subject_id"])
    if s is None:
        continue
    sid, sub = s["site_id"], s["subject_id"]
    rand = d(s["randomization_date"])
    vname = v["visit_name"]
    target = d(v["target_date"])
    tol = TOL[vname]
    st = v["status"]
    if st == "MISSED":
        add(sid, sub, "MAJOR", "VISIT_MISSED", [v["visit_id"], sub], visit_name=vname)
    elif st == "SCHEDULED" and not v.get("actual_date"):
        if target + timedelta(days=tol) < AUDIT:
            add(sid, sub, "MAJOR", "VISIT_MISSED", [v["visit_id"], sub], visit_name=vname)
    elif st == "COMPLETED":
        actual = d(v["actual_date"])
        if abs((actual - target).days) > tol:
            add(sid, sub, "MINOR", "VISIT_OUT_OF_WINDOW", [v["visit_id"], sub], visit_name=vname)
        if not v["lab_draw_completed"]:
            add(sid, sub, "MAJOR", "MISSED_LAB_DRAW", [v["visit_id"], sub], visit_name=vname)
    for m in v.get("concomitant_meds", []):
        name = m["name"].lower()
        if name not in PROHIBITED:
            continue
        ms = d(m["start_date"])
        me = d(m["end_date"]) if m.get("end_date") else date(9999, 12, 31)
        if me >= rand - timedelta(days=14):
            prohibited_hits.setdefault((sub, name), []).append(v["visit_id"])

for (sub, name), vids in sorted(prohibited_hits.items()):
    s = SUB[sub]
    add(s["site_id"], sub, "MAJOR", "PROHIBITED_CONMED", vids + [sub], suffix=name)

for a in saes:
    if not a.get("serious_flag"):
        continue
    sid, sub = a["site_id"], a["subject_id"]
    if not a.get("sponsor_reported_ts"):
        ev = [a["sae_id"], sub] + [m["msg_id"] for m in chats if m.get("refs", {}).get("sae_id") == a["sae_id"]]
        add(sid, sub, "CRITICAL", "SAE_NOT_REPORTED", ev)
        continue
    t0, t1 = ts(a["site_awareness_ts"]), ts(a["sponsor_reported_ts"])
    raw = (t1 - t0).total_seconds() / 3600.0
    paused, hit = overlap_hours(t0, t1, OUTAGES)
    if raw - paused > 24.0:
        ev = [a["sae_id"], sub]
        for w in hit:
            ev += [w[3], w[4]]
        add(sid, sub, "CRITICAL", "SAE_LATE_REPORT", ev)

site_out = []
for sid in sorted(sites):
    devs = sorted([x for x in deviations if x["site_id"] == sid], key=lambda x: x["deviation_key"])
    counts = {k: sum(1 for x in devs if x["severity"] == k) for k in SEVS}
    C, M = counts["CRITICAL"], counts["MAJOR"]
    S = sum(1 for x in devs if x["code"] in SAE_CODES)
    if C >= 2 or (S >= 1 and M >= 1):
        rating = "AUDIT_HOLD"
    elif M >= 2 or C == 1:
        rating = "CAPA_REQUIRED"
    else:
        rating = "COMPLIANT"
    site_out.append({
        "site_id": sid,
        "subjects_audited": sum(1 for s in rand_subjects if s["site_id"] == sid),
        "deviation_counts": counts,
        "late_or_unreported_sae_count": S,
        "compliance_rating": rating,
        "deviations": [{k: x[k] for k in ("deviation_key", "subject_id", "severity", "code", "visit_name", "evidence_ids")} for x in devs],
    })

waived.sort(key=lambda w: (w["subject_id"], w["waiver_id"]))
summary = {
    "sites_audited": len(site_out),
    "subjects_audited": len(rand_subjects),
    "total_deviations": len(deviations),
    "deviation_counts": {k: sum(1 for x in deviations if x["severity"] == k) for k in SEVS},
    "late_or_unreported_sae_count": sum(1 for x in deviations if x["code"] in SAE_CODES),
    "site_rating_counts": {r: sum(1 for s in site_out if s["compliance_rating"] == r) for r in RATINGS},
    "waived_exception_count": len(waived),
}
doc = {"protocol_id": "NRM-204", "audit_date": "2026-11-30", "sites": site_out,
       "waived_exceptions": waived, "trial_summary": summary}
path = os.path.join(APP, "output", "nrm204_site_compliance_audit.json")
with open(path, "w", encoding="utf-8") as f:
    json.dump(doc, f, indent=2)
    f.write("\n")
print("wrote", path)
PY

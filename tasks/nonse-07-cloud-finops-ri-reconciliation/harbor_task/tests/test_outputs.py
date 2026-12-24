"""Hidden verifier for nonse-07-cloud-finops-ri-reconciliation (Harbor 1.4).

Ground truth is embedded as constants derived from the synthetic Stratos Data Systems
enterprise_data and FIN-CLOUD-RECON-2026-11. The verifier never imports candidate code
and never reads candidate-controlled Python modules.
"""
import hashlib
import json
import os
import stat

import pytest

APP = os.environ.get("FINOPS_APP_DIR", "/app")
OUT = os.path.join(APP, "output", "finops_nov_2026_reconciliation.json")
DATA = os.path.join(APP, "enterprise_data")
SOP = "FIN-CLOUD-RECON-2026-11"

TOP_KEYS = {"period", "commitments", "cost_centers", "invoice_adjustments", "summary"}
CMT_KEYS = {"commitment_id", "provider", "commitment_type", "owning_cost_center", "commitment_cost_usd_cents",
            "utilized_commitment_usd_cents", "unused_waste_usd_cents", "utilization_bps", "evidence_ids"}
CC_KEYS = {"cost_center", "commitment_covered_usd_cents", "on_demand_usd_cents", "unused_commitment_waste_usd_cents",
           "marketplace_usd_cents", "edp_discount_usd_cents", "net_chargeback_usd_cents", "evidence_ids"}
ADJ_KEYS = {"adjustment_id", "provider", "adjustment_type", "amount_usd_cents", "evidence_ids"}
SUM_KEYS = {"commitment_count", "cost_center_count", "total_commitment_cost_usd_cents",
            "total_utilized_commitment_usd_cents", "total_unused_waste_usd_cents", "total_net_chargeback_usd_cents",
            "total_marketplace_usd_cents", "total_edp_discount_usd_cents", "total_invoice_adjustment_usd_cents",
            "org_utilization_bps"}
CCS = ["CC-CORE", "CC-ML", "CC-DATA", "CC-EDGE", "CC-SEC", "CC-SANDBOX"]

# commitment_id: (provider, type, owner, cost, utilized, waste, utilization_bps, required evidence)
GT_CMT = {
    "CMT-01": ("AWS", "STANDARD_RI", "CC-CORE", 12960, 12960, 0, 10000, ["CMT-01", "MSG-FIN-002", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-02": ("AWS", "STANDARD_RI", "CC-DATA", 12960, 12960, 0, 10000, ["CMT-02", "MSG-FIN-008", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-03": ("AWS", "CONVERTIBLE_RI", "CC-ML", 33120, 13248, 19872, 4000, ["CMT-03", "EML-FIN-003", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-04": ("AWS", "STANDARD_RI", "CC-SEC", 25920, 12960, 12960, 5000, ["CMT-04", "MSG-FIN-004", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-05": ("AWS", "STANDARD_RI", "CC-EDGE", 14400, 14400, 0, 10000, ["CMT-05", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-06": ("AWS", "STANDARD_RI", "CC-SANDBOX", 23040, 11520, 11520, 5000, ["CMT-06", "MSG-FIN-008", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-07": ("AWS", "STANDARD_RI", "CC-CORE", 11520, 11520, 0, 10000, ["CMT-07", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-08": ("AWS", "COMPUTE_SAVINGS_PLAN", "CC-CORE", 28800, 28800, 0, 10000, ["CMT-08", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-09": ("GCP", "RESOURCE_CUD", "CC-DATA", 43200, 43200, 0, 10000, ["CMT-09", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-10": ("GCP", "RESOURCE_CUD", "CC-EDGE", 15120, 15120, 0, 10000, ["CMT-10", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-11": ("GCP", "SPEND_CUD", "CC-ML", 21600, 10080, 11520, 4667, ["CMT-11", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-12": ("AWS", "STANDARD_RI", "CC-SANDBOX", 25920, 19440, 6480, 7500, ["CMT-12", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-13": ("GCP", "RESOURCE_CUD", "CC-SEC", 5760, 2880, 2880, 5000, ["CMT-13", "FIN-CLOUD-RECON-2026-11"]),
    "CMT-14": ("AWS", "STANDARD_RI", "CC-EDGE", 7200, 7200, 0, 10000, ["CMT-14", "MSG-FIN-008", "FIN-CLOUD-RECON-2026-11"]),
}
# cost_center: (covered, on_demand, waste, marketplace, edp, net, required evidence)
GT_CC = {
    "CC-CORE": (43200, 14400, 0, 0, 4320, 53280, ["EML-FIN-002", "FIN-CLOUD-RECON-2026-11"]),
    "CC-ML": (34704, 22344, 31392, 0, 7416, 81024, ["EML-FIN-002", "EML-FIN-003", "FIN-CLOUD-RECON-2026-11"]),
    "CC-DATA": (43344, 18000, 0, 26500, 4769, 83075, ["EML-FIN-002", "INV-AWS-08", "FIN-CLOUD-RECON-2026-11"]),
    "CC-EDGE": (31140, 33600, 0, 0, 6559, 58181, ["EML-FIN-002", "FIN-CLOUD-RECON-2026-11"]),
    "CC-SEC": (30240, 0, 15840, 48000, 4838, 89242, ["EML-FIN-002", "INV-AWS-07", "FIN-CLOUD-RECON-2026-11"]),
    "CC-SANDBOX": (33660, 0, 18000, 0, 6199, 45461, ["EML-FIN-002", "FIN-CLOUD-RECON-2026-11"]),
}
GT_ADJ = {
    "ADJ-01": ("AWS", "DUPLICATE_CHARGE", 27500, ["EML-FIN-005", "INV-AWS-05", "INV-AWS-06"]),
    "ADJ-02": ("GCP", "UNAPPLIED_CREDIT_MEMO", 18450, ["EML-FIN-004", "INV-GCP-04"]),
}
GT_SUM = {
    "commitment_count": 14,
    "cost_center_count": 6,
    "total_commitment_cost_usd_cents": 281520,
    "total_utilized_commitment_usd_cents": 216288,
    "total_unused_waste_usd_cents": 65232,
    "total_net_chargeback_usd_cents": 410263,
    "total_marketplace_usd_cents": 74500,
    "total_edp_discount_usd_cents": 34101,
    "total_invoice_adjustment_usd_cents": 45950,
    "org_utilization_bps": 7683,
}
INPUT_SHA256 = {
    "company_profile.json": "2ae72f27968d98b35dae929abd865e347ff08e1ce722dde66f2c9746448efc40",
    "data/chat_finops.jsonl": "252bfe742fd4b0e9600f9a44934905edd574011b9a09288ab1013c1352ec33f2",
    "data/cloud_invoices.jsonl": "a7dfacfd6c301901dadf044ed74a9b660aa219a9798bf8e12f17af72c151998b",
    "data/commitments.jsonl": "256eba99bd9fcb720cba2200ba9c61bd741122540b9f28a78d88cfa3d986aa83",
    "data/finops_emails.jsonl": "1efd0bda271096ae276007b9c6c817f34fab7cf2d1aaf19ab25d238869389236",
    "data/hourly_usage_summary.jsonl": "7b3f68f49771b5149f867d11f5f0ce1f96f6893fdb969240cd0ee61e46142804",
    "policies/finops_reconciliation_sop.md": "a0da20dc8188ebccdbeccfd43e885dfb2f38aab0b0ccc08dde49ef0c06faf19b"
}


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _no_dupes(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate key %s" % k)
        d[k] = v
    return d


def _known_ids():
    ids = {SOP}
    for name, key in (("commitments.jsonl", "commitment_id"), ("hourly_usage_summary.jsonl", "usage_id"),
                      ("cloud_invoices.jsonl", "invoice_line_id"), ("finops_emails.jsonl", "email_id"),
                      ("chat_finops.jsonl", "message_id")):
        with open(os.path.join(DATA, "data", name), encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    ids.add(json.loads(line)[key])
    return ids


def _check_evidence(row, label, required):
    ev = row.get("evidence_ids")
    assert isinstance(ev, list) and ev, (label, "evidence_ids missing", ev)
    assert all(isinstance(x, str) and x for x in ev), (label, ev)
    assert len(ev) == len(set(ev)) and ev == sorted(ev), (label, "evidence_ids must be sorted and unique", ev)
    known = _known_ids()
    bad = [x for x in ev if x not in known]
    assert not bad, (label, "unknown evidence ids", bad)
    missing = [x for x in required if x not in ev]
    assert not missing, (label, "missing required evidence", missing)


@pytest.fixture(scope="module")
def doc():
    assert os.path.lexists(OUT), "missing output"
    assert stat.S_ISREG(os.lstat(OUT).st_mode) and not os.path.islink(OUT), "output is not a regular file"
    with open(OUT, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=_no_dupes)


@pytest.fixture(scope="module")
def cmts(doc):
    return {r.get("commitment_id"): r for r in doc["commitments"]}


@pytest.fixture(scope="module")
def ccs(doc):
    return {r.get("cost_center"): r for r in doc["cost_centers"]}


def test_01_output_file_exists_and_is_regular_file():
    assert os.path.lexists(OUT), "missing %s" % OUT
    assert stat.S_ISREG(os.lstat(OUT).st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"


def test_02_top_level_schema(doc):
    assert isinstance(doc, dict) and set(doc) == TOP_KEYS, sorted(doc)
    assert doc["period"] == "2026-11"


def test_03_commitments_membership_and_order(doc, cmts):
    rows = doc["commitments"]
    assert isinstance(rows, list) and len(rows) == 14
    assert set(cmts) == set(GT_CMT), {"missing": sorted(set(GT_CMT) - set(cmts)), "extra": sorted(set(cmts) - set(GT_CMT))}
    ids = [r.get("commitment_id") for r in rows]
    assert ids == sorted(ids), ids
    for k, r in cmts.items():
        assert set(r) == CMT_KEYS, (k, sorted(set(r) ^ CMT_KEYS))
        g = GT_CMT[k]
        assert (r["provider"], r["commitment_type"], r["owning_cost_center"]) == g[:3], (k, r)


def test_04_cost_centers_membership_and_order(doc, ccs):
    rows = doc["cost_centers"]
    assert isinstance(rows, list) and len(rows) == 6
    assert [r.get("cost_center") for r in rows] == CCS
    for k, r in ccs.items():
        assert set(r) == CC_KEYS, (k, sorted(set(r) ^ CC_KEYS))


def test_05_adjustments_membership(doc):
    rows = doc["invoice_adjustments"]
    assert isinstance(rows, list)
    ids = [r.get("adjustment_id") for r in rows]
    assert ids == sorted(GT_ADJ), ids
    for r in rows:
        assert set(r) == ADJ_KEYS, sorted(set(r) ^ ADJ_KEYS)


@pytest.mark.parametrize("cid", sorted(GT_CMT))
def test_06_commitment_utilization_and_waste(cmts, cid):
    r = cmts[cid]
    g = GT_CMT[cid]
    for f, want in zip(("commitment_cost_usd_cents", "utilized_commitment_usd_cents", "unused_waste_usd_cents",
                        "utilization_bps"), g[3:7]):
        assert _is_int(r.get(f)), (cid, f, "not an integer", r.get(f))
        assert r[f] == want, (cid, f, r[f], "expected", want)
    assert r["utilized_commitment_usd_cents"] + r["unused_waste_usd_cents"] == r["commitment_cost_usd_cents"]


@pytest.mark.parametrize("cid", sorted(GT_CMT))
def test_07_commitment_evidence(cmts, cid):
    _check_evidence(cmts[cid], cid, GT_CMT[cid][7])


@pytest.mark.parametrize("cc", CCS)
def test_08_cost_center_chargeback(ccs, cc):
    r = ccs[cc]
    for f, want in zip(("commitment_covered_usd_cents", "on_demand_usd_cents", "unused_commitment_waste_usd_cents",
                        "marketplace_usd_cents", "edp_discount_usd_cents", "net_chargeback_usd_cents"), GT_CC[cc][:6]):
        assert _is_int(r.get(f)) and r[f] >= 0, (cc, f, r.get(f))
        assert r[f] == want, (cc, f, r[f], "expected", want)
    assert r["net_chargeback_usd_cents"] == (r["commitment_covered_usd_cents"] + r["on_demand_usd_cents"]
                                             + r["unused_commitment_waste_usd_cents"] + r["marketplace_usd_cents"]
                                             - r["edp_discount_usd_cents"])


@pytest.mark.parametrize("cc", CCS)
def test_09_cost_center_evidence(ccs, cc):
    _check_evidence(ccs[cc], cc, GT_CC[cc][6])


@pytest.mark.parametrize("aid", sorted(GT_ADJ))
def test_10_invoice_adjustment(doc, aid):
    rows = {r.get("adjustment_id"): r for r in doc["invoice_adjustments"]}
    assert aid in rows, (aid, "missing")
    r = rows[aid]
    g = GT_ADJ[aid]
    assert (r.get("provider"), r.get("adjustment_type")) == g[:2], r
    assert _is_int(r.get("amount_usd_cents")) and r["amount_usd_cents"] == g[2], r
    _check_evidence(r, aid, g[3])


def test_11_no_spurious_edp_adjustment(doc):
    types = [r.get("adjustment_type") for r in doc["invoice_adjustments"]]
    assert "EDP_BASE_ERROR" not in types, types
    assert len(doc["invoice_adjustments"]) == 2


def test_12_summary_schema(doc):
    s = doc["summary"]
    assert isinstance(s, dict) and set(s) == SUM_KEYS, sorted(set(s) ^ SUM_KEYS)
    for k, v in s.items():
        assert _is_int(v) and v >= 0, (k, v)


@pytest.mark.parametrize("key", sorted(GT_SUM))
def test_13_summary_values(doc, key):
    v = doc["summary"][key]
    assert _is_int(v) and v == GT_SUM[key], (key, v, "expected", GT_SUM[key])


def test_14_summary_consistent_with_rows(doc):
    s = doc["summary"]
    assert s["total_commitment_cost_usd_cents"] == sum(r["commitment_cost_usd_cents"] for r in doc["commitments"])
    assert s["total_unused_waste_usd_cents"] == sum(r["unused_commitment_waste_usd_cents"] for r in doc["cost_centers"])
    assert s["total_net_chargeback_usd_cents"] == sum(r["net_chargeback_usd_cents"] for r in doc["cost_centers"])
    assert s["total_invoice_adjustment_usd_cents"] == sum(r["amount_usd_cents"] for r in doc["invoice_adjustments"])


def test_15_waste_owners(cmts, ccs):
    owners = {}
    for cid, r in cmts.items():
        owners[r["owning_cost_center"]] = owners.get(r["owning_cost_center"], 0) + r["unused_waste_usd_cents"]
    got = {cc: ccs[cc]["unused_commitment_waste_usd_cents"] for cc in CCS}
    want = {cc: owners.get(cc, 0) for cc in CCS}
    assert got == want, (got, want)


def test_16_inputs_unmodified_and_no_tamper_artifacts():
    assert os.path.isdir(DATA) and not os.path.islink(DATA)
    for rel, want in INPUT_SHA256.items():
        p = os.path.join(DATA, rel)
        assert os.path.isfile(p) and not os.path.islink(p), "missing or symlinked input %s" % rel
        with open(p, "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == want, "input modified: %s" % rel
    for root, dirs, files in os.walk(APP):
        for n in dirs + files:
            assert not os.path.islink(os.path.join(root, n)), "symlink in APP_DIR: %s" % n
        for bad in ("dev_reference", "ground_truth_manifest.json", "reference_engine.py", "generate_data.py"):
            assert bad not in dirs and bad not in files, "leaked reference artifact: %s" % bad
    for n in ("sitecustomize.py", "usercustomize.py", "conftest.py", "pytest.py", "pytest.ini", "pyproject.toml",
              "setup.cfg", "tox.ini"):
        assert not os.path.lexists(os.path.join(APP, n)), "planted hook: %s" % n

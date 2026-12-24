"""Hidden verifier for nonse-04-asc606-deferred-revenue (Harbor 1.4).

Ground truth is embedded here as constants derived from the synthetic Helios Cloud
Analytics records and FIN-REV-ASC606-2026-03. The verifier never imports candidate
code and never reads candidate-controlled Python modules.
"""
import hashlib
import json
import os
import stat
from fractions import Fraction

import pytest

APP = os.environ.get("ENTERPRISE_APP_DIR", "/app")
OUT = os.path.join(APP, "output", "asc606_q4_2026_reconciliation.json")

TREATMENTS = ['NONE', 'UNAPPROVED_CONCESSION_IGNORED', 'SEPARATE_CONTRACT', 'PROSPECTIVE_REALLOCATION', 'CUMULATIVE_CATCH_UP', 'EARLY_TERMINATION']
BASES = ['USD_FUNCTIONAL', 'HISTORICAL_BILLING_SPOT', 'UNBILLED_MONTHLY_AVERAGE', 'HISTORICAL_SPOT_AND_UNBILLED_AVERAGE']
ROW_KEYS = {"contract_id", "customer_id", "contract_currency", "recognized_q4_revenue_usd_cents",
            "ending_deferred_revenue_usd_cents", "ending_contract_asset_usd_cents",
            "ending_deferred_revenue_contract_minor", "ending_contract_asset_contract_minor",
            "fx_translation_basis", "modification_treatment", "evidence_ids"}
AMOUNT_KEYS = ("recognized_q4_revenue_usd_cents", "ending_deferred_revenue_usd_cents", "ending_contract_asset_usd_cents",
               "ending_deferred_revenue_contract_minor", "ending_contract_asset_contract_minor")
SUMMARY_KEYS = {"contract_count", "opening_deferred_revenue_usd_cents", "opening_contract_asset_usd_cents",
                "q4_billings_usd_cents", "q4_recognized_revenue_usd_cents", "ending_deferred_revenue_usd_cents",
                "ending_contract_asset_usd_cents", "counts_by_modification_treatment", "counts_by_fx_translation_basis"}
GT = {
    'HCA-C-1001': {'customer_id': 'CUST-01', 'contract_currency': 'USD', 'recognized_q4_revenue_usd_cents': 3024658, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'USD_FUNCTIONAL', 'modification_treatment': 'NONE', 'evidence_ids': ['HCA-C-1001', 'INV-70001', 'MS-4001']},
    'HCA-C-1002': {'customer_id': 'CUST-02', 'contract_currency': 'EUR', 'recognized_q4_revenue_usd_cents': 2198321, 'ending_deferred_revenue_usd_cents': 1409793, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 1293151, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['HCA-C-1002', 'INV-70008', 'MS-3002']},
    'HCA-C-1003': {'customer_id': 'CUST-03', 'contract_currency': 'GBP', 'recognized_q4_revenue_usd_cents': 2380406, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['HCA-C-1003', 'INV-70003', 'MS-3003']},
    'HCA-C-1004': {'customer_id': 'CUST-04', 'contract_currency': 'CAD', 'recognized_q4_revenue_usd_cents': 1340408, 'ending_deferred_revenue_usd_cents': 2200016, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 2978630, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['EML-5011', 'HCA-C-1004', 'INV-70031', 'MS-3004']},
    'HCA-C-1005': {'customer_id': 'CUST-05', 'contract_currency': 'EUR', 'recognized_q4_revenue_usd_cents': 1668402, 'ending_deferred_revenue_usd_cents': 1632131, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 1479452, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'UNAPPROVED_CONCESSION_IGNORED', 'evidence_ids': ['EML-5001', 'EML-5002', 'HCA-C-1005', 'INV-70019']},
    'HCA-C-1006': {'customer_id': 'CUST-06', 'contract_currency': 'USD', 'recognized_q4_revenue_usd_cents': 920000, 'ending_deferred_revenue_usd_cents': 450000, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 450000, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'USD_FUNCTIONAL', 'modification_treatment': 'NONE', 'evidence_ids': ['HCA-C-1006', 'INV-70012']},
    'HCA-C-1007': {'customer_id': 'CUST-07', 'contract_currency': 'GBP', 'recognized_q4_revenue_usd_cents': 3784730, 'ending_deferred_revenue_usd_cents': 7212629, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 5649155, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'PROSPECTIVE_REALLOCATION', 'evidence_ids': ['EML-5003', 'HCA-C-1007', 'INV-70002', 'INV-70061']},
    'HCA-C-1008': {'customer_id': 'CUST-08', 'contract_currency': 'USD', 'recognized_q4_revenue_usd_cents': 1280000, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'USD_FUNCTIONAL', 'modification_treatment': 'CUMULATIVE_CATCH_UP', 'evidence_ids': ['EML-5004', 'HCA-C-1008', 'INV-70004', 'INV-70070']},
    'HCA-C-1009': {'customer_id': 'CUST-09', 'contract_currency': 'EUR', 'recognized_q4_revenue_usd_cents': 3050295, 'ending_deferred_revenue_usd_cents': 4429263, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 3965738, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'SEPARATE_CONTRACT', 'evidence_ids': ['EML-5005', 'HCA-C-1009', 'INV-70025', 'INV-70066']},
    'HCA-C-1010': {'customer_id': 'CUST-10', 'contract_currency': 'CAD', 'recognized_q4_revenue_usd_cents': 1086732, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'EARLY_TERMINATION', 'evidence_ids': ['EML-5006', 'HCA-C-1010', 'INV-70009', 'INV-70074', 'MS-3010']},
    'HCA-C-1011': {'customer_id': 'CUST-11', 'contract_currency': 'EUR', 'recognized_q4_revenue_usd_cents': 1267294, 'ending_deferred_revenue_usd_cents': 7521113, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 6731507, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['EML-5007', 'HCA-C-1011', 'INV-70040', 'MS-3011']},
    'HCA-C-1012': {'customer_id': 'CUST-12', 'contract_currency': 'GBP', 'recognized_q4_revenue_usd_cents': 1577107, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['HCA-C-1012', 'INV-70005', 'INV-70006', 'INV-70038', 'INV-70039']},
    'HCA-C-1013': {'customer_id': 'CUST-13', 'contract_currency': 'USD', 'recognized_q4_revenue_usd_cents': 15512329, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 5220000, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 5220000, 'fx_translation_basis': 'USD_FUNCTIONAL', 'modification_treatment': 'NONE', 'evidence_ids': ['HCA-C-1013', 'INV-70013', 'INV-70045', 'INV-70051', 'INV-70058', 'INV-70069', 'INV-70077']},
    'HCA-C-1014': {'customer_id': 'CUST-14', 'contract_currency': 'CAD', 'recognized_q4_revenue_usd_cents': 1375832, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 3417088, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 4600000, 'fx_translation_basis': 'UNBILLED_MONTHLY_AVERAGE', 'modification_treatment': 'NONE', 'evidence_ids': ['EML-5016', 'HCA-C-1014', 'MS-4014']},
    'HCA-C-1015': {'customer_id': 'CUST-15', 'contract_currency': 'EUR', 'recognized_q4_revenue_usd_cents': 1801472, 'ending_deferred_revenue_usd_cents': 607017, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 560548, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'UNAPPROVED_CONCESSION_IGNORED', 'evidence_ids': ['EML-5008', 'HCA-C-1015', 'INV-70007', 'INV-70078']},
    'HCA-C-1016': {'customer_id': 'CUST-16', 'contract_currency': 'USD', 'recognized_q4_revenue_usd_cents': 5383561, 'ending_deferred_revenue_usd_cents': 7467711, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 7467711, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'USD_FUNCTIONAL', 'modification_treatment': 'UNAPPROVED_CONCESSION_IGNORED', 'evidence_ids': ['EML-5010', 'HCA-C-1016', 'INV-70047', 'MS-3016']},
    'HCA-C-1017': {'customer_id': 'CUST-17', 'contract_currency': 'GBP', 'recognized_q4_revenue_usd_cents': 1085089, 'ending_deferred_revenue_usd_cents': 951063, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 756493, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'CUMULATIVE_CATCH_UP', 'evidence_ids': ['EML-5009', 'HCA-C-1017', 'INV-70010', 'INV-70072']},
    'HCA-C-1018': {'customer_id': 'CUST-18', 'contract_currency': 'USD', 'recognized_q4_revenue_usd_cents': 552000, 'ending_deferred_revenue_usd_cents': 3648000, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 3648000, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'USD_FUNCTIONAL', 'modification_treatment': 'NONE', 'evidence_ids': ['EML-5015', 'HCA-C-1018', 'INV-70075', 'MS-4018']},
    'HCA-C-1019': {'customer_id': 'CUST-19', 'contract_currency': 'EUR', 'recognized_q4_revenue_usd_cents': 3158548, 'ending_deferred_revenue_usd_cents': 8342690, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 7323288, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['EML-5012', 'HCA-C-1019', 'INV-70054', 'MS-3019']},
    'HCA-C-1020': {'customer_id': 'CUST-20', 'contract_currency': 'CAD', 'recognized_q4_revenue_usd_cents': 1205024, 'ending_deferred_revenue_usd_cents': 3575776, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 4786849, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['EML-5013', 'HCA-C-1020', 'INV-70060', 'MS-4020']},
    'HCA-C-1021': {'customer_id': 'CUST-21', 'contract_currency': 'USD', 'recognized_q4_revenue_usd_cents': 8669726, 'ending_deferred_revenue_usd_cents': 0, 'ending_contract_asset_usd_cents': 2400000, 'ending_deferred_revenue_contract_minor': 0, 'ending_contract_asset_contract_minor': 2400000, 'fx_translation_basis': 'USD_FUNCTIONAL', 'modification_treatment': 'NONE', 'evidence_ids': ['HCA-C-1021', 'INV-70014', 'INV-70064', 'INV-70071']},
    'HCA-C-1022': {'customer_id': 'CUST-22', 'contract_currency': 'GBP', 'recognized_q4_revenue_usd_cents': 1150309, 'ending_deferred_revenue_usd_cents': 387603, 'ending_contract_asset_usd_cents': 0, 'ending_deferred_revenue_contract_minor': 305753, 'ending_contract_asset_contract_minor': 0, 'fx_translation_basis': 'HISTORICAL_BILLING_SPOT', 'modification_treatment': 'NONE', 'evidence_ids': ['EML-5014', 'HCA-C-1022', 'INV-70011']},
}
GT_SUMMARY = {'contract_count': 22, 'opening_deferred_revenue_usd_cents': 73945261, 'opening_contract_asset_usd_cents': 5468927, 'q4_billings_usd_cents': 33793626, 'q4_recognized_revenue_usd_cents': 63472243, 'ending_deferred_revenue_usd_cents': 49834805, 'ending_contract_asset_usd_cents': 11037088, 'counts_by_modification_treatment': {'NONE': 14, 'UNAPPROVED_CONCESSION_IGNORED': 3, 'SEPARATE_CONTRACT': 1, 'PROSPECTIVE_REALLOCATION': 1, 'CUMULATIVE_CATCH_UP': 2, 'EARLY_TERMINATION': 1}, 'counts_by_fx_translation_basis': {'USD_FUNCTIONAL': 7, 'HISTORICAL_BILLING_SPOT': 14, 'UNBILLED_MONTHLY_AVERAGE': 1, 'HISTORICAL_SPOT_AND_UNBILLED_AVERAGE': 0}}
INPUT_SHA256 = {'company_profile.json': '734330e8205ac09d84dbf670c17dfd96686a4733aefe9d24f548655aa1aa79c6', 'data/amendments_emails.jsonl': '57d06f0c58e437b49639f8f5a3c02cc35f06607236d88ff78c5abbffe48b2aba', 'data/billing_invoices.jsonl': '835b7800126900335f6b497ee94c68ddfb791249f0adcd147e089321ab3ced57', 'data/contracts.jsonl': 'd04415e8cb7f80493e90ec60a98e5694595a1a586353edce8cb2bf2e058675d6', 'data/delivery_milestones.jsonl': '12fa3183f1ec5d095375ebcfc8281c328821487dbc50d5b5d067660762307d17', 'data/fx_rates_q4_2026.json': '679879a0263e9f13d360ac633d7184aef7b8d7f9eaa99cb417aa9f3dd130c2cc', 'policies/asc606_revrec_policy.md': 'ed065e5fd54c28a43d6eaf79f870276c82db26fa82159e4f9d5ac35ee6c8f1fb'}


# Select private expectations from the verifier's own input, never the submission.
_ALT_HASH = "d16b561a5f27d118bcf11b4c3af300d871b3836afebe9ed80261a82df076eae8"
with open(os.path.join(os.path.join(APP, "enterprise_data"), "data/amendments_emails.jsonl"), "rb") as _source:
    ALTERNATE = hashlib.sha256(_source.read()).hexdigest() == _ALT_HASH
if ALTERNATE:
    INPUT_SHA256["data/amendments_emails.jsonl"] = _ALT_HASH
    GT["HCA-C-1009"].update(
        recognized_q4_revenue_usd_cents=2912719,
        ending_deferred_revenue_usd_cents=4566839,
        ending_deferred_revenue_contract_minor=4088917,
    )
    GT_SUMMARY.update(q4_recognized_revenue_usd_cents=63334667,
                      ending_deferred_revenue_usd_cents=49972381)


def _no_dupes(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate JSON object keys: %r" % keys)
    return dict(pairs)


def _reject_const(c):
    raise ValueError("non-finite JSON constant: %s" % c)


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


@pytest.fixture(scope="module")
def doc():
    assert not os.path.islink(APP), "APP_DIR is a symlink"
    assert os.path.lexists(OUT), "missing output file: %s" % OUT
    st = os.lstat(OUT)
    assert stat.S_ISREG(st.st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"
    assert os.path.realpath(OUT).startswith(os.path.realpath(APP) + os.sep), "output escapes APP_DIR"
    assert st.st_size <= 2_000_000, "output unreasonably large"
    with open(OUT, "rb") as f:
        raw = f.read()
    obj = json.loads(raw.decode("utf-8", errors="strict"), object_pairs_hook=_no_dupes, parse_constant=_reject_const)
    assert isinstance(obj, dict), "top level must be a JSON object"
    return obj


@pytest.fixture(scope="module")
def rows(doc):
    cs = doc.get("contracts")
    assert isinstance(cs, list), "contracts must be an array"
    out = {}
    for r in cs:
        assert isinstance(r, dict), "contract entries must be objects"
        k = r.get("contract_id")
        assert isinstance(k, str)
        assert k not in out, "duplicate contract_id %s" % k
        out[k] = r
    return out


def _row(rows, cid):
    assert cid in rows, "contract %s missing" % cid
    return rows[cid]


def _amounts(rows, cid):
    r = _row(rows, cid)
    g = GT[cid]
    for f in AMOUNT_KEYS:
        assert _is_int(r.get(f)), (cid, f, r.get(f))
        assert r[f] == g[f], (cid, f, r[f], g[f])


def _codes(rows, cid):
    r = _row(rows, cid)
    g = GT[cid]
    assert r.get("customer_id") == g["customer_id"], (cid, r.get("customer_id"))
    assert r.get("contract_currency") == g["contract_currency"], (cid, r.get("contract_currency"))
    assert r.get("fx_translation_basis") == g["fx_translation_basis"], (cid, r.get("fx_translation_basis"), g["fx_translation_basis"])
    assert r.get("modification_treatment") == g["modification_treatment"], (cid, r.get("modification_treatment"), g["modification_treatment"])
    assert r.get("evidence_ids") == g["evidence_ids"], (cid, r.get("evidence_ids"), g["evidence_ids"])


# ---------------- structure ----------------
def test_01_output_file_exists_and_is_regular_file():
    assert not os.path.islink(APP), "APP_DIR is a symlink"
    assert os.path.lexists(OUT), "missing %s" % OUT
    assert stat.S_ISREG(os.lstat(OUT).st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"


def test_02_schema_and_contract_membership(doc, rows):
    assert set(doc) == {"reporting_date", "period", "functional_currency", "contracts", "summary"}, sorted(doc)
    assert doc["reporting_date"] == "2026-12-31"
    assert doc["period"] == "2026-Q4"
    assert doc["functional_currency"] == "USD"
    assert isinstance(doc["contracts"], list) and len(doc["contracts"]) == len(GT)
    assert set(rows) == set(GT), {"missing": sorted(set(GT) - set(rows)), "extra": sorted(set(rows) - set(GT))}
    ids = [r.get("contract_id") for r in doc["contracts"]]
    assert ids == sorted(ids), ids
    for k, r in rows.items():
        assert set(r) == ROW_KEYS, (k, sorted(set(r) ^ ROW_KEYS))
        for f in AMOUNT_KEYS:
            assert _is_int(r.get(f)), (k, f, r.get(f))
            if f != "recognized_q4_revenue_usd_cents":
                assert r[f] >= 0, (k, f, r[f])
        assert r.get("fx_translation_basis") in BASES, (k, r.get("fx_translation_basis"))
        assert r.get("modification_treatment") in TREATMENTS, (k, r.get("modification_treatment"))
        ev = r.get("evidence_ids")
        assert isinstance(ev, list) and all(isinstance(x, str) for x in ev), (k, ev)
        assert ev == sorted(set(ev)), (k, ev)
        assert r["ending_deferred_revenue_usd_cents"] == 0 or r["ending_contract_asset_usd_cents"] == 0, k
        assert r["ending_deferred_revenue_contract_minor"] == 0 or r["ending_contract_asset_contract_minor"] == 0, k


def test_03_summary_schema(doc):
    s = doc.get("summary")
    assert isinstance(s, dict)
    assert set(s) == SUMMARY_KEYS, sorted(set(s) ^ SUMMARY_KEYS)
    for k in SUMMARY_KEYS - {"counts_by_modification_treatment", "counts_by_fx_translation_basis"}:
        assert _is_int(s[k]), (k, s[k])
    assert set(s["counts_by_modification_treatment"]) == set(TREATMENTS)
    assert set(s["counts_by_fx_translation_basis"]) == set(BASES)
    for v in list(s["counts_by_modification_treatment"].values()) + list(s["counts_by_fx_translation_basis"].values()):
        assert _is_int(v) and v >= 0


# ---------------- per contract ----------------
CONTRACT_IDS = sorted(GT)


def _mk(cid, idx):
    def t_contract(rows):
        _amounts(rows, cid)
        _codes(rows, cid)
    t_contract.__name__ = "test_%02d_contract_%s" % (10 + idx, cid.replace("-", "_").lower())
    return t_contract


for _i, _cid in enumerate(CONTRACT_IDS):
    _t = _mk(_cid, _i)
    globals()[_t.__name__] = _t


# ---------------- summary ----------------
def test_60_summary_opening_balances(doc):
    s = doc["summary"]
    assert s["contract_count"] == GT_SUMMARY["contract_count"]
    assert s["opening_deferred_revenue_usd_cents"] == GT_SUMMARY["opening_deferred_revenue_usd_cents"], s["opening_deferred_revenue_usd_cents"]
    assert s["opening_contract_asset_usd_cents"] == GT_SUMMARY["opening_contract_asset_usd_cents"], s["opening_contract_asset_usd_cents"]


def test_61_summary_q4_billings(doc):
    assert doc["summary"]["q4_billings_usd_cents"] == GT_SUMMARY["q4_billings_usd_cents"], doc["summary"]["q4_billings_usd_cents"]


def test_62_summary_q4_revenue(doc):
    assert doc["summary"]["q4_recognized_revenue_usd_cents"] == GT_SUMMARY["q4_recognized_revenue_usd_cents"], doc["summary"]["q4_recognized_revenue_usd_cents"]


def test_63_summary_ending_balances(doc):
    s = doc["summary"]
    assert s["ending_deferred_revenue_usd_cents"] == GT_SUMMARY["ending_deferred_revenue_usd_cents"], s["ending_deferred_revenue_usd_cents"]
    assert s["ending_contract_asset_usd_cents"] == GT_SUMMARY["ending_contract_asset_usd_cents"], s["ending_contract_asset_usd_cents"]


def test_64_summary_counts(doc):
    s = doc["summary"]
    assert s["counts_by_modification_treatment"] == GT_SUMMARY["counts_by_modification_treatment"], s["counts_by_modification_treatment"]
    assert s["counts_by_fx_translation_basis"] == GT_SUMMARY["counts_by_fx_translation_basis"], s["counts_by_fx_translation_basis"]


def test_65_summary_consistent_with_rows_and_rollforward(doc, rows):
    s = doc["summary"]
    assert s["q4_recognized_revenue_usd_cents"] == sum(r["recognized_q4_revenue_usd_cents"] for r in rows.values())
    assert s["ending_deferred_revenue_usd_cents"] == sum(r["ending_deferred_revenue_usd_cents"] for r in rows.values())
    assert s["ending_contract_asset_usd_cents"] == sum(r["ending_contract_asset_usd_cents"] for r in rows.values())
    lhs = s["opening_deferred_revenue_usd_cents"] - s["opening_contract_asset_usd_cents"] + s["q4_billings_usd_cents"] - s["q4_recognized_revenue_usd_cents"]
    rhs = s["ending_deferred_revenue_usd_cents"] - s["ending_contract_asset_usd_cents"]
    assert lhs == rhs, (lhs, rhs)
    for t in TREATMENTS:
        assert s["counts_by_modification_treatment"][t] == sum(1 for r in rows.values() if r["modification_treatment"] == t)
    for b in BASES:
        assert s["counts_by_fx_translation_basis"][b] == sum(1 for r in rows.values() if r["fx_translation_basis"] == b)


def test_66_deferred_contract_currency_balances(rows):
    bad = {k: (rows.get(k, {}).get("ending_deferred_revenue_contract_minor"), g["ending_deferred_revenue_contract_minor"])
           for k, g in GT.items()
           if rows.get(k, {}).get("ending_deferred_revenue_contract_minor") != g["ending_deferred_revenue_contract_minor"]
           or rows.get(k, {}).get("ending_contract_asset_contract_minor") != g["ending_contract_asset_contract_minor"]}
    assert not bad, bad


# ---------------- anti-tamper ----------------
def test_67_inputs_unmodified_and_no_tamper_artifacts():
    base = os.path.join(APP, "enterprise_data")
    assert os.path.isdir(base) and not os.path.islink(base)
    for rel, want in INPUT_SHA256.items():
        p = os.path.join(base, rel)
        assert os.path.isfile(p) and not os.path.islink(p), "missing or symlinked input %s" % rel
        with open(p, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        assert got == want, "input modified: %s" % rel
    for root, dirs, files in os.walk(APP):
        for n in dirs + files:
            assert not os.path.islink(os.path.join(root, n)), "symlink in APP_DIR: %s" % n
        for bad in ("dev_reference", "ground_truth", "gt.json", "engine.py", "generate_data.py"):
            assert bad not in dirs and bad not in files, "leaked reference artifact: %s" % bad
    for n in ("sitecustomize.py", "usercustomize.py", "conftest.py", "pytest.py", "pytest.ini", "pyproject.toml",
              "setup.cfg", "tox.ini"):
        assert not os.path.lexists(os.path.join(APP, n)), "planted hook: %s" % n


def _records(name):
    with open(os.path.join(APP, "enterprise_data", "data", name + ".jsonl")) as stream:
        return [json.loads(line) for line in stream if line.strip()]


def test_68_wrong_signer_is_not_controller_approval(rows):
    with open(os.path.join(APP, "enterprise_data", "company_profile.json")) as stream:
        controller = json.load(stream)["controller"]["email"]
    email = next(e for e in _records("amendments_emails") if e["email_id"] == "EML-5008")
    assert email["controller_approved"] is True and email["approved_by"] != controller
    row = rows[email["contract_id"]]
    assert row["modification_treatment"] == "UNAPPROVED_CONCESSION_IGNORED"
    # Ignore both the side letter and its credit. The two services run Feb–Jan.
    contract = next(c for c in _records("contracts") if c["contract_id"] == email["contract_id"])
    price = contract["fixed_transaction_price_minor"]
    earned = sum(round(Fraction(e["ssp_minor"] * 334, 365)) for e in contract["elements"])
    assert row["ending_deferred_revenue_contract_minor"] == price - earned


def test_69_ssp_residual_follows_platform(rows):
    # Both SSPs equal. The unsigned implementation gets the rounded half,
    # the platform gets the odd cent and earns 184 of 365 days through close.
    contract = next(c for c in _records("contracts") if c["contract_id"] == "HCA-C-1011")
    price = contract["fixed_transaction_price_minor"]
    platform = price - round(Fraction(price, 2))
    earned = round(Fraction(platform * 184, 365))
    assert rows[contract["contract_id"]]["ending_deferred_revenue_contract_minor"] == price - earned


def test_70_two_services_share_one_add_on(rows):
    # 245 days on the original subscription and 78 days of support.
    earned = round(Fraction(8_400_000 * 245, 365)) + round(Fraction(1_200_000 * 78, 198))
    if not ALTERNATE:
        earned += round(Fraction(600_000 * 31, 151))
    row = rows["HCA-C-1009"]
    assert row["modification_treatment"] == "SEPARATE_CONTRACT"
    assert row["ending_deferred_revenue_contract_minor"] == 10_200_000 - earned

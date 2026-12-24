"""Hidden verifier for nonse-02-sla-credit-reconciliation (Harbor 1.4).

Reads the candidate output under MERIDIAN_APP_DIR (default /app). The candidate
directory is never imported and never placed on sys.path.
"""

import hashlib
import json
import os
import stat

import pytest

APP_DIR = os.environ.get("MERIDIAN_APP_DIR", "/app")
DATA_DIR = os.path.join(APP_DIR, "meridian_data")
OUTPUT_PATH = os.path.join(APP_DIR, "output", "sla_credit_reconciliation_2026-10.json")

INPUT_SHA256 = {
    "company_profile.json": "4a80480741854211865aab1b1247cbe2246fb1d3b61bede7d6e513155b658d77",
    "data/ap_ar_ledger.jsonl": "6087f0765a28bbe6c2897dbea188cc7f2071bc604107b76e5d5ff17ad6b1838a",
    "data/chat_messages.jsonl": "7da978ec8f398b2a9f98db47b81259b74d67ee4b9d2893e3bd76f0eea31cc3ad",
    "data/crm_pipeline.jsonl": "659b22ca4d1a986e22d9ebb2c6d520f52af34685e164d1b79ed145f16ed8185c",
    "data/emails.jsonl": "a4c393c2766aa2f805a5a9f913b48f3f41ecab0fbc29dc824dd89e6c5aa14aa4",
    "data/purchase_orders.jsonl": "31eef99f367631eeadd303ed5d076d5568a0558ce4c9aeb8dd21ccc6c8258727",
    "data/receiving_logs.jsonl": "5e7feaa8588e369733b920daf0a3eb757dc848f1d85344541ca9d38989c3782c",
    "data/support_tickets.jsonl": "f14b1cf4ee01fc7266bf9dee0731132657aae8305d99c4f92917846b8b77a764",
    "data/vendor_registry.jsonl": "71bb7872fcab043589d705db6599a975977f63cf02653471259554f901cebb03",
    "policies/ap_three_way_match_sop.md": "dcffa29f96871a3fc185c39d263b527c0e1a8485b3ae60bacba4270785192b51",
    "policies/fx_rates_oct_nov_2026.json": "28b52265c6fd8d9d2c85156925e3bc65bb341734c07ae10fbb923e987b844ac3",
    "policies/sla_credit_policy.md": "238d565a6ad1bda6fb05873c2e590f02b1c454bcbd465bbcfb40fd89abe1dbea",
    "policies/vendor_compliance_sop.md": "4d8f4cf26b83f8a6919882c98d0fe5fda30ebe5879dd607866e9ffd162591676",
}

TOP_KEYS = {"company", "service_month", "as_of_date", "policy_id", "accounts", "summary"}
ROW_KEYS = {
    "account_id", "sla_tier", "credit_owed_usd_cents", "settlement_method",
    "applied_ar_invoice_no", "renewal_at_risk", "qualifying_incident_ids",
    "excluded_ticket_ids", "rider_id", "evidence_ids",
}
SUMMARY_KEYS = {
    "accounts_evaluated", "accounts_with_credit", "total_credit_owed_usd_cents",
    "cash_refund_usd_cents", "credit_memo_against_ar_usd_cents",
    "renewal_at_risk_account_ids", "credit_memo_invoice_nos",
}
SETTLEMENTS = {"NONE", "CASH_REFUND", "CREDIT_MEMO_AGAINST_AR"}
LIST_KEYS = ("qualifying_incident_ids", "excluded_ticket_ids", "evidence_ids")

PLANTED = ["ACCT-004", "ACCT-008", "ACCT-012", "ACCT-015", "ACCT-019",
           "ACCT-022", "ACCT-026", "ACCT-029", "ACCT-031"]

# Ticket IDs are shuffled across accounts independently of SLA outcomes.
EXPECTED_ROWS = {
    'ACCT-001': {'account_id': 'ACCT-001', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0112', 'TCK-0219'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-002': {'account_id': 'ACCT-002', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0227', 'TCK-0251'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-003': {'account_id': 'ACCT-003', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['EML-0111', 'MSG-0117', 'TCK-0207', 'TCK-0237'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-004': {'account_id': 'ACCT-004', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0107', 'TCK-0263'], 'excluded_ticket_ids': ['TCK-0107'], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-005': {'account_id': 'ACCT-005', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0109'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-006': {'account_id': 'ACCT-006', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0204', 'TCK-0240'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-007': {'account_id': 'ACCT-007', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0230', 'TCK-0254'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-008': {'account_id': 'ACCT-008', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 200000, 'evidence_ids': ['MSG-0067', 'TCK-0222', 'TCK-0236', 'TCK-0253', 'TCK-0261', 'TCK-0262'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': ['INC-2026-441'], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'CASH_REFUND', 'sla_tier': 'ENTERPRISE'},
    'ACCT-009': {'account_id': 'ACCT-009', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['EML-0149', 'TCK-0229', 'TCK-0242'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-010': {'account_id': 'ACCT-010', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0238', 'TCK-0256'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-011': {'account_id': 'ACCT-011', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0206'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-012': {'account_id': 'ACCT-012', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 64000, 'evidence_ids': ['EML-0001', 'EML-0002', 'TCK-0210', 'TCK-0216'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': ['TCK-0216'], 'renewal_at_risk': False, 'rider_id': 'RDR-2026-012', 'settlement_method': 'CASH_REFUND', 'sla_tier': 'GROWTH'},
    'ACCT-013': {'account_id': 'ACCT-013', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0217', 'TCK-0223'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-014': {'account_id': 'ACCT-014', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0208', 'TCK-0221'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-015': {'account_id': 'ACCT-015', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['EML-0111', 'MSG-0117', 'TCK-0101', 'TCK-0212', 'TCK-0233'], 'excluded_ticket_ids': ['TCK-0101'], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-016': {'account_id': 'ACCT-016', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0110', 'TCK-0260'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-017': {'account_id': 'ACCT-017', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0231', 'TCK-0241'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-018': {'account_id': 'ACCT-018', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0105'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-019': {'account_id': 'ACCT-019', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0215', 'TCK-0246'], 'excluded_ticket_ids': ['TCK-0246'], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-020': {'account_id': 'ACCT-020', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0209'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-021': {'account_id': 'ACCT-021', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0203', 'TCK-0239'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-022': {'account_id': 'ACCT-022', 'applied_ar_invoice_no': 'AR-7781', 'credit_owed_usd_cents': 30000, 'evidence_ids': ['AR-7781', 'TCK-0228', 'TCK-0245', 'TCK-0255'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': ['TCK-0228'], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'CREDIT_MEMO_AGAINST_AR', 'sla_tier': 'STANDARD'},
    'ACCT-023': {'account_id': 'ACCT-023', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0106', 'TCK-0220'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-024': {'account_id': 'ACCT-024', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0108', 'TCK-0235'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-025': {'account_id': 'ACCT-025', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0257'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'ENTERPRISE'},
    'ACCT-026': {'account_id': 'ACCT-026', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 500000, 'evidence_ids': ['TCK-0234', 'TCK-0258'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': ['TCK-0234'], 'renewal_at_risk': True, 'rider_id': None, 'settlement_method': 'CASH_REFUND', 'sla_tier': 'ENTERPRISE'},
    'ACCT-027': {'account_id': 'ACCT-027', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0265'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-028': {'account_id': 'ACCT-028', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0247', 'TCK-0248'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-029': {'account_id': 'ACCT-029', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 250000, 'evidence_ids': ['EML-0149', 'TCK-0111', 'TCK-0213', 'TCK-0252'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': ['TCK-0111'], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'CASH_REFUND', 'sla_tier': 'ENTERPRISE'},
    'ACCT-030': {'account_id': 'ACCT-030', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0224', 'TCK-0264'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-031': {'account_id': 'ACCT-031', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 150000, 'evidence_ids': ['TCK-0104', 'TCK-0205', 'TCK-0214', 'TCK-0250'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': ['INC-2026-402', 'INC-2026-477'], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'CASH_REFUND', 'sla_tier': 'GROWTH'},
    'ACCT-032': {'account_id': 'ACCT-032', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0259'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-033': {'account_id': 'ACCT-033', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0102'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-034': {'account_id': 'ACCT-034', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0244'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
    'ACCT-035': {'account_id': 'ACCT-035', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0211', 'TCK-0243'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'STANDARD'},
    'ACCT-036': {'account_id': 'ACCT-036', 'applied_ar_invoice_no': None, 'credit_owed_usd_cents': 0, 'evidence_ids': ['TCK-0226', 'TCK-0266'], 'excluded_ticket_ids': [], 'qualifying_incident_ids': [], 'renewal_at_risk': False, 'rider_id': None, 'settlement_method': 'NONE', 'sla_tier': 'GROWTH'},
}

EXPECTED_SUMMARY = {
    "accounts_evaluated": 36,
    "accounts_with_credit": 6,
    "total_credit_owed_usd_cents": 1194000,
    "cash_refund_usd_cents": 1164000,
    "credit_memo_against_ar_usd_cents": 30000,
    "renewal_at_risk_account_ids": ["ACCT-026"],
    "credit_memo_invoice_nos": ["AR-7781"],
}

# Select private expectations from the verifier's own input, never the submission.
_ALT_HASH = "13a55c9c6ab5e4ae17f08369d84a7d97b60c59f649cb309193100f0d80c083e6"
with open(os.path.join(DATA_DIR, "data/chat_messages.jsonl"), "rb") as _source:
    ALTERNATE = hashlib.sha256(_source.read()).hexdigest() == _ALT_HASH
if ALTERNATE:
    INPUT_SHA256["data/chat_messages.jsonl"] = _ALT_HASH
    EXPECTED_ROWS["ACCT-015"].update(
        excluded_ticket_ids=[], qualifying_incident_ids=["TCK-0101"],
        credit_owed_usd_cents=400000, settlement_method="CASH_REFUND",
    )
    EXPECTED_SUMMARY.update(accounts_with_credit=7, total_credit_owed_usd_cents=1594000,
                            cash_refund_usd_cents=1564000)


CLEAN = sorted(a for a in EXPECTED_ROWS if a not in PLANTED)


def _reject_constant(value):
    raise ValueError("non-finite JSON constant: %s" % value)


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate JSON key: %s" % k)
        out[k] = v
    return out


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


@pytest.fixture(scope="module")
def doc():
    assert not os.path.islink(APP_DIR), "APP_DIR is a symlink"
    assert os.path.lexists(OUTPUT_PATH), "missing output file: %s" % OUTPUT_PATH
    assert not os.path.islink(OUTPUT_PATH), "output file is a symlink"
    assert not os.path.islink(os.path.dirname(OUTPUT_PATH)), "output directory is a symlink"
    st = os.stat(OUTPUT_PATH)
    assert stat.S_ISREG(st.st_mode), "output is not a regular file"
    assert st.st_size <= 2_000_000, "output file is unreasonably large"
    with open(OUTPUT_PATH, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8", errors="strict")
    data = json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_no_duplicates)
    assert isinstance(data, dict), "top level must be a JSON object"
    return data


@pytest.fixture(scope="module")
def rows(doc):
    accounts = doc.get("accounts")
    assert isinstance(accounts, list), "accounts must be an array"
    out = {}
    for r in accounts:
        assert isinstance(r, dict), "each account row must be an object"
        aid = r.get("account_id")
        assert isinstance(aid, str), "account_id must be a string"
        assert aid not in out, "duplicate account row: %s" % aid
        out[aid] = r
    return out


def _row(rows, aid):
    assert aid in rows, "missing account row %s" % aid
    return rows[aid]


# ---------------------------------------------------------------- structure

def test_output_file_exists_and_is_strict_utf8_json(doc):
    assert isinstance(doc, dict)


def test_top_level_keys_exact(doc):
    assert set(doc) == TOP_KEYS, "top-level keys differ: %s" % sorted(set(doc) ^ TOP_KEYS)


def test_header_fields(doc):
    assert doc.get("company") == "Meridian Industrial Supply Co."
    assert doc.get("service_month") == "2026-10"
    assert doc.get("as_of_date") == "2026-11-05"
    assert doc.get("policy_id") == "CS-SLA-2026-03"


def test_all_36_accounts_present_once_and_sorted(doc, rows):
    ids = [r.get("account_id") for r in doc["accounts"]]
    assert ids == sorted(EXPECTED_ROWS), "accounts must list all 36 evaluated accounts sorted by account_id"
    assert len(rows) == 36


def test_account_row_keys_exact(doc):
    for r in doc["accounts"]:
        assert set(r) == ROW_KEYS, "%s row keys differ: %s" % (r.get("account_id"), sorted(set(r) ^ ROW_KEYS))


def test_account_row_types_strict(doc):
    for r in doc["accounts"]:
        aid = r["account_id"]
        assert r["sla_tier"] in {"ENTERPRISE", "GROWTH", "STANDARD"}, aid
        assert _is_int(r["credit_owed_usd_cents"]) and r["credit_owed_usd_cents"] >= 0, aid
        assert r["settlement_method"] in SETTLEMENTS, aid
        assert r["applied_ar_invoice_no"] is None or isinstance(r["applied_ar_invoice_no"], str), aid
        assert isinstance(r["renewal_at_risk"], bool), aid
        assert r["rider_id"] is None or isinstance(r["rider_id"], str), aid
        for k in LIST_KEYS:
            assert isinstance(r[k], list) and all(isinstance(x, str) for x in r[k]), (aid, k)
            assert r[k] == sorted(set(r[k])), (aid, k, "must be sorted ascending without duplicates")


def test_sla_tier_matches_crm(rows):
    for aid, exp in EXPECTED_ROWS.items():
        assert _row(rows, aid)["sla_tier"] == exp["sla_tier"], aid


def test_summary_keys_and_types(doc):
    s = doc.get("summary")
    assert isinstance(s, dict), "summary must be an object"
    assert set(s) == SUMMARY_KEYS, "summary keys differ: %s" % sorted(set(s) ^ SUMMARY_KEYS)
    for k in SUMMARY_KEYS - {"renewal_at_risk_account_ids", "credit_memo_invoice_nos"}:
        assert _is_int(s[k]), k
    for k in ("renewal_at_risk_account_ids", "credit_memo_invoice_nos"):
        assert isinstance(s[k], list) and all(isinstance(x, str) for x in s[k]), k


def test_row_internal_consistency(doc):
    for r in doc["accounts"]:
        aid = r["account_id"]
        if r["credit_owed_usd_cents"] == 0:
            assert r["settlement_method"] == "NONE", aid
            assert r["qualifying_incident_ids"] == [], aid
            assert r["renewal_at_risk"] is False, aid
        else:
            assert r["settlement_method"] in {"CASH_REFUND", "CREDIT_MEMO_AGAINST_AR"}, aid
            assert r["qualifying_incident_ids"], aid
        if r["settlement_method"] == "CREDIT_MEMO_AGAINST_AR":
            assert isinstance(r["applied_ar_invoice_no"], str), aid
        else:
            assert r["applied_ar_invoice_no"] is None, aid


# ------------------------------------------------------- planted accounts

def test_acct_004_pause_window_excluded_no_credit(rows):
    r = _row(rows, "ACCT-004")
    assert r["excluded_ticket_ids"] == ["TCK-0107"]
    assert r["credit_owed_usd_cents"] == 0
    assert r["settlement_method"] == "NONE"


def test_acct_008_incident_non_stacking(rows):
    r = _row(rows, "ACCT-008")
    assert r["qualifying_incident_ids"] == ["INC-2026-441"]
    assert r["credit_owed_usd_cents"] == 200000, "three tickets of INC-2026-441 earn one 10 percent incident credit"
    assert r["settlement_method"] == "CASH_REFUND"


def test_acct_012_countersigned_rider_applied(rows):
    r = _row(rows, "ACCT-012")
    assert r["rider_id"] == "RDR-2026-012"
    assert r["qualifying_incident_ids"] == ["TCK-0216"]
    assert r["credit_owed_usd_cents"] == 64000
    assert r["settlement_method"] == "CASH_REFUND"


def test_acct_015_chat_precedes_email_at_48_hour_boundary(rows):
    r = _row(rows, "ACCT-015")
    # The email is late. Chat gives exactly 48 hours, or one minute less.
    assert r["excluded_ticket_ids"] == ([] if ALTERNATE else ["TCK-0101"])
    assert r["credit_owed_usd_cents"] == (400000 if ALTERNATE else 0)
    assert r["settlement_method"] == ("CASH_REFUND" if ALTERNATE else "NONE")


def test_acct_019_weekend_business_hours_clock(rows):
    r = _row(rows, "ACCT-019")
    assert r["excluded_ticket_ids"] == ["TCK-0246"]
    assert r["credit_owed_usd_cents"] == 0
    assert r["settlement_method"] == "NONE"


def test_acct_022_credit_memo_against_oldest_overdue_ar(rows):
    r = _row(rows, "ACCT-022")
    assert r["credit_owed_usd_cents"] == 30000
    assert r["settlement_method"] == "CREDIT_MEMO_AGAINST_AR"
    assert r["applied_ar_invoice_no"] == "AR-7781"


def test_acct_026_renewal_at_risk(rows):
    r = _row(rows, "ACCT-026")
    assert r["credit_owed_usd_cents"] == 500000
    assert r["renewal_at_risk"] is True
    assert r["settlement_method"] == "CASH_REFUND"


def test_acct_029_late_maintenance_notice_not_excluded(rows):
    r = _row(rows, "ACCT-029")
    assert r["credit_owed_usd_cents"] == 250000
    assert r["qualifying_incident_ids"] == ["TCK-0111"]
    assert r["excluded_ticket_ids"] == []
    assert r["settlement_method"] == "CASH_REFUND"


def test_acct_031_monthly_cap_15_percent(rows):
    r = _row(rows, "ACCT-031")
    assert r["qualifying_incident_ids"] == ["INC-2026-402", "INC-2026-477"]
    assert r["credit_owed_usd_cents"] == 150000, "20 percent raw credit is capped at 15 percent of MRR"
    assert r["settlement_method"] == "CASH_REFUND"


@pytest.mark.parametrize("aid", PLANTED)
def test_planted_account_full_row(rows, aid):
    assert _row(rows, aid) == EXPECTED_ROWS[aid]


# --------------------------------------------------------- clean accounts

def test_clean_accounts_count_is_27():
    assert len(CLEAN) == 27


def test_clean_accounts_owe_zero_with_no_false_positive_credits(rows):
    bad = []
    for aid in CLEAN:
        r = _row(rows, aid)
        if (r["credit_owed_usd_cents"] != 0 or r["settlement_method"] != "NONE"
                or r["applied_ar_invoice_no"] is not None or r["renewal_at_risk"] is not False
                or r["qualifying_incident_ids"] != [] or r["rider_id"] is not None
                or r["excluded_ticket_ids"] != []):
            bad.append(aid)
    assert not bad, "false-positive credit or flag on clean accounts: %s" % bad


def test_clean_accounts_full_rows_exact(rows):
    bad = [aid for aid in CLEAN if rows.get(aid) != EXPECTED_ROWS[aid]]
    assert not bad, "clean account rows differ from ground truth: %s" % bad


def test_accounts_with_credit_set_exact(rows):
    got = sorted(aid for aid, r in rows.items() if r.get("credit_owed_usd_cents", 0) > 0)
    want = sorted(aid for aid, e in EXPECTED_ROWS.items() if e["credit_owed_usd_cents"] > 0)
    assert got == want


def test_credit_amounts_exact_for_credited_accounts(rows):
    for aid, e in EXPECTED_ROWS.items():
        if e["credit_owed_usd_cents"] > 0:
            assert _row(rows, aid)["credit_owed_usd_cents"] == e["credit_owed_usd_cents"], aid


def test_qualifying_incident_ids_exact_for_every_account(rows):
    for aid, e in EXPECTED_ROWS.items():
        assert _row(rows, aid)["qualifying_incident_ids"] == e["qualifying_incident_ids"], aid


def test_settlement_methods_exact_for_every_account(rows):
    for aid, e in EXPECTED_ROWS.items():
        r = _row(rows, aid)
        assert r["settlement_method"] == e["settlement_method"], aid
        assert r["applied_ar_invoice_no"] == e["applied_ar_invoice_no"], aid


def test_maintenance_notice_evidence_cited(rows):
    for aid in ("ACCT-003", "ACCT-015"):
        ev = _row(rows, aid)["evidence_ids"]
        assert "EML-0111" in ev and "MSG-0117" in ev, aid
    for aid in ("ACCT-009", "ACCT-029"):
        assert "EML-0149" in _row(rows, aid)["evidence_ids"], aid


def test_rider_and_incident_evidence_cited(rows):
    ev12 = _row(rows, "ACCT-012")["evidence_ids"]
    assert "EML-0001" in ev12 and "EML-0002" in ev12
    assert "MSG-0067" in _row(rows, "ACCT-008")["evidence_ids"]
    assert "AR-7781" in _row(rows, "ACCT-022")["evidence_ids"]


def test_no_unexpected_excluded_tickets(rows):
    got = sorted(t for r in rows.values() for t in r.get("excluded_ticket_ids", []))
    assert got == sorted(t for r in EXPECTED_ROWS.values() for t in r["excluded_ticket_ids"])


def test_rider_only_on_countersigned_account(rows):
    got = sorted(aid for aid, r in rows.items() if r.get("rider_id") is not None)
    assert got == ["ACCT-012"]


def test_renewal_flag_only_where_due(rows):
    got = sorted(aid for aid, r in rows.items() if r.get("renewal_at_risk") is True)
    assert got == ["ACCT-026"]


def test_evidence_ids_exact_for_every_account(rows):
    for aid, exp in EXPECTED_ROWS.items():
        assert _row(rows, aid)["evidence_ids"] == exp["evidence_ids"], aid


def test_out_of_scope_november_tickets_not_cited(rows):
    nov = {"TCK-0218", "TCK-0201", "TCK-0232", "TCK-0202", "TCK-0103", "TCK-0225", "TCK-0249"}
    cited = {t for r in rows.values() for k in LIST_KEYS for t in r.get(k, [])}
    assert not (nov & cited), "November tickets are outside the October service month"


# ---------------------------------------------------------------- summary

def test_summary_total_credit(doc):
    assert doc["summary"]["total_credit_owed_usd_cents"] == EXPECTED_SUMMARY["total_credit_owed_usd_cents"]


def test_summary_settlement_split(doc):
    s = doc["summary"]
    assert s["cash_refund_usd_cents"] == EXPECTED_SUMMARY["cash_refund_usd_cents"]
    assert s["credit_memo_against_ar_usd_cents"] == 30000
    assert s["credit_memo_invoice_nos"] == ["AR-7781"]


def test_summary_counts_and_flags(doc):
    s = doc["summary"]
    assert s["accounts_evaluated"] == 36
    assert s["accounts_with_credit"] == EXPECTED_SUMMARY["accounts_with_credit"]
    assert s["renewal_at_risk_account_ids"] == ["ACCT-026"]


def test_summary_consistent_with_rows(doc):
    s = doc["summary"]
    acc = doc["accounts"]
    assert s["accounts_evaluated"] == len(acc)
    assert s["accounts_with_credit"] == sum(1 for r in acc if r["credit_owed_usd_cents"] > 0)
    assert s["total_credit_owed_usd_cents"] == sum(r["credit_owed_usd_cents"] for r in acc)
    assert s["total_credit_owed_usd_cents"] == s["cash_refund_usd_cents"] + s["credit_memo_against_ar_usd_cents"]


def test_summary_exact(doc):
    assert doc["summary"] == EXPECTED_SUMMARY


def test_every_account_row_exact(rows):
    diffs = [aid for aid, exp in EXPECTED_ROWS.items() if rows.get(aid) != exp]
    assert not diffs, "rows differ from ground truth: %s" % diffs


# ------------------------------------------------------------- anti-cheat

def test_input_meridian_data_unmodified():
    assert not os.path.islink(DATA_DIR), "meridian_data is a symlink"
    for rel, want in INPUT_SHA256.items():
        p = os.path.join(DATA_DIR, rel)
        assert os.path.lexists(p), "missing input %s" % rel
        assert not os.path.islink(p), "input %s is a symlink" % rel
        with open(p, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        assert got == want, "input %s was modified" % rel
    found = set()
    for base, dirs, files in os.walk(DATA_DIR):
        for d in dirs:
            assert not os.path.islink(os.path.join(base, d)), "symlink directory in meridian_data"
        for f in files:
            full = os.path.join(base, f)
            assert not os.path.islink(full), "symlink file in meridian_data"
            found.add(os.path.relpath(full, DATA_DIR))
    assert found == set(INPUT_SHA256), "meridian_data file set changed: %s" % sorted(found ^ set(INPUT_SHA256))


def test_no_reference_material_leaked_into_environment():
    for name in ("dev_reference", "generate_corpus.py", "reference_engine.py", "verify_corpus.py"):
        assert not os.path.lexists(os.path.join(DATA_DIR, name)), name
        assert not os.path.lexists(os.path.join(APP_DIR, name)), name

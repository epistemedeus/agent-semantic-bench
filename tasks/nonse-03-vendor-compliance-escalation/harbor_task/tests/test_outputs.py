"""Hidden verifier for nonse-03-vendor-compliance-escalation (Harbor 1.4).

Reads the candidate app directory from MERIDIAN_APP_DIR. Expected outcomes were
derived from the vendor compliance policy and the pinned input records.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat

import pytest

APP_DIR = os.environ.get("MERIDIAN_APP_DIR", "/app")
DATA_ROOT = os.path.join(APP_DIR, "meridian_data")
OUTPUT = os.path.join(APP_DIR, "output", "vendor_compliance_escalations_2026-11-05.json")

INPUT_SHA256 = {
    "company_profile.json": "4a80480741854211865aab1b1247cbe2246fb1d3b61bede7d6e513155b658d77",
    "data/ap_ar_ledger.jsonl": "6087f0765a28bbe6c2897dbea188cc7f2071bc604107b76e5d5ff17ad6b1838a",
    "data/chat_messages.jsonl": "b1c92c5185f276b42cb8e93d01b79eb2c4a36ec4c0a5311459ebe2a35d45608a",
    "data/crm_pipeline.jsonl": "659b22ca4d1a986e22d9ebb2c6d520f52af34685e164d1b79ed145f16ed8185c",
    "data/emails.jsonl": "21e5a3c058977085200efd174f578917b07f3f06e5a3dd2f842028d1fcd5b6b0",
    "data/purchase_orders.jsonl": "ba65a37b007d8cd9fd6274af26d7d9f5db582ac84055d7eeba801d47bbcb413b",
    "data/receiving_logs.jsonl": "5e7feaa8588e369733b920daf0a3eb757dc848f1d85344541ca9d38989c3782c",
    "data/support_tickets.jsonl": "212447a5e4172af7c674aed3fb6f4c3b1cc60542ca2271b8c98c0ce56ca613a2",
    "data/vendor_registry.jsonl": "71bb7872fcab043589d705db6599a975977f63cf02653471259554f901cebb03",
    "policies/ap_three_way_match_sop.md": "dcffa29f96871a3fc185c39d263b527c0e1a8485b3ae60bacba4270785192b51",
    "policies/fx_rates_oct_nov_2026.json": "28b52265c6fd8d9d2c85156925e3bc65bb341734c07ae10fbb923e987b844ac3",
    "policies/sla_credit_policy.md": "238d565a6ad1bda6fb05873c2e590f02b1c454bcbd465bbcfb40fd89abe1dbea",
    "policies/vendor_compliance_sop.md": "4d8f4cf26b83f8a6919882c98d0fe5fda30ebe5879dd607866e9ffd162591676",
}

ACTIONS = [
    "ESCALATE_LEGAL_FRAUD",
    "BLOCK_PAYMENT",
    "REQUIRE_VP_RETRO_APPROVAL",
    "APPLY_WITHHOLDING",
    "CLEAR_AFTER_REGISTRY_UPDATE",
    "COMPLIANT_NO_ACTION",
]
ROUTE = {
    "ESCALATE_LEGAL_FRAUD": ("simone.adler@meridian-ind.example", "#exec-finance"),
    "BLOCK_PAYMENT": ("ruth.ellison@meridian-ind.example", "#vendor-compliance"),
    "REQUIRE_VP_RETRO_APPROVAL": ("helen.okafor@meridian-ind.example", "#exec-finance"),
    "APPLY_WITHHOLDING": ("marcus.hale@meridian-ind.example", "#ap-ops"),
    "CLEAR_AFTER_REGISTRY_UPDATE": ("ruth.ellison@meridian-ind.example", "#vendor-compliance"),
    "COMPLIANT_NO_ACTION": ("ruth.ellison@meridian-ind.example", "#vendor-compliance"),
}
FINDING_VOCAB = {
    "COI_RENEWED_NOT_RECORDED",
    "COI_LIMIT_BELOW_MINIMUM",
    "COI_EXPIRED_BEYOND_GRACE",
    "COI_EXPIRED_IN_GRACE",
    "W8BENE_EXPIRED",
    "W8BENE_MISSING",
    "BANK_CHANGE_BEC_SUSPECTED",
    "BANK_CHANGE_VERIFIED_REGISTRY_STALE",
    "SPLIT_PO_THRESHOLD_EVASION",
}
ENTRY_KEYS = {
    "vendor_id", "legal_name", "primary_action", "secondary_actions", "withholding_rate_bps",
    "escalation_owner_email", "escalation_channel", "finding_codes", "evidence_ids",
}
ALL_IDS = ["VEND-%03d" % i for i in range(1, 28)]

RUTH = ("ruth.ellison@meridian-ind.example", "#vendor-compliance")
SIMONE = ("simone.adler@meridian-ind.example", "#exec-finance")

EXPECTED = {}
for _vid in ALL_IDS:
    EXPECTED[_vid] = {
        "primary_action": "COMPLIANT_NO_ACTION",
        "secondary_actions": [],
        "withholding_rate_bps": 0,
        "route": RUTH,
        "finding_codes": [],
        "evidence_ids": [_vid],
    }
EXPECTED["VEND-014"].update(primary_action="ESCALATE_LEGAL_FRAUD", secondary_actions=["BLOCK_PAYMENT"],
                            route=SIMONE, finding_codes=["BANK_CHANGE_BEC_SUSPECTED"],
                            evidence_ids=["EML-0188", "MSG-0199", "VEND-014"])
EXPECTED["VEND-018"].update(primary_action="ESCALATE_LEGAL_FRAUD", secondary_actions=["BLOCK_PAYMENT"],
                            route=SIMONE, finding_codes=["BANK_CHANGE_BEC_SUSPECTED"],
                            evidence_ids=["EML-0210", "VEND-018"])
EXPECTED["VEND-019"].update(primary_action="APPLY_WITHHOLDING", withholding_rate_bps=3000,
                            route=("marcus.hale@meridian-ind.example", "#ap-ops"),
                            finding_codes=["W8BENE_EXPIRED"], evidence_ids=["VEND-019"])
EXPECTED["VEND-021"].update(primary_action="CLEAR_AFTER_REGISTRY_UPDATE",
                            finding_codes=["COI_RENEWED_NOT_RECORDED"],
                            evidence_ids=["EML-0190", "VEND-021"])
EXPECTED["VEND-022"].update(primary_action="BLOCK_PAYMENT", finding_codes=["COI_LIMIT_BELOW_MINIMUM"],
                            evidence_ids=["VEND-022"])
EXPECTED["VEND-023"].update(primary_action="CLEAR_AFTER_REGISTRY_UPDATE",
                            finding_codes=["BANK_CHANGE_VERIFIED_REGISTRY_STALE"],
                            evidence_ids=["EML-0126", "MSG-0141", "MSG-0142", "VEND-023"])
EXPECTED["VEND-024"].update(primary_action="REQUIRE_VP_RETRO_APPROVAL",
                            route=("helen.okafor@meridian-ind.example", "#exec-finance"),
                            finding_codes=["SPLIT_PO_THRESHOLD_EVASION"],
                            evidence_ids=["MSG-0138", "PO-2026-0241", "PO-2026-0242", "PO-2026-0243", "VEND-024"])
EXPECTED["VEND-004"].update(primary_action="REQUIRE_VP_RETRO_APPROVAL",
                            route=ROUTE["REQUIRE_VP_RETRO_APPROVAL"],
                            finding_codes=["SPLIT_PO_THRESHOLD_EVASION"],
                            evidence_ids=["PO-2026-0441", "PO-2026-0442", "PO-2026-0443", "VEND-004"])
EXPECTED_COUNTS = {
    "APPLY_WITHHOLDING": 1,
    "BLOCK_PAYMENT": 1,
    "CLEAR_AFTER_REGISTRY_UPDATE": 2,
    "COMPLIANT_NO_ACTION": 19,
    "ESCALATE_LEGAL_FRAUD": 2,
    "REQUIRE_VP_RETRO_APPROVAL": 2,
}
# Select private expectations from the verifier's own input, never the submission.
_ALT_HASH = "09a2a1fd2f0d63ec391a4667a527a69789b9b9ee5f8780566b317ea3351d3513"
with open(os.path.join(DATA_ROOT, "data/purchase_orders.jsonl"), "rb") as _source:
    ALTERNATE = hashlib.sha256(_source.read()).hexdigest() == _ALT_HASH
if ALTERNATE:
    INPUT_SHA256["data/purchase_orders.jsonl"] = _ALT_HASH
    EXPECTED["VEND-001"].update(primary_action="REQUIRE_VP_RETRO_APPROVAL",
                                route=ROUTE["REQUIRE_VP_RETRO_APPROVAL"],
                                finding_codes=["SPLIT_PO_THRESHOLD_EVASION"],
                                evidence_ids=["PO-2026-0411", "PO-2026-0412", "VEND-001"])
    EXPECTED_COUNTS["COMPLIANT_NO_ACTION"] -= 1
    EXPECTED_COUNTS["REQUIRE_VP_RETRO_APPROVAL"] += 1


ACTIONED = sorted(v for v in ALL_IDS if EXPECTED[v]["primary_action"] != "COMPLIANT_NO_ACTION")


def _reject_constant(value):
    raise ValueError("non-standard JSON constant: %s" % value)


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate JSON object keys: %s" % keys)
    return dict(pairs)


@pytest.fixture(scope="session")
def raw_bytes():
    assert os.path.lexists(OUTPUT), "missing output file %s" % OUTPUT
    assert not os.path.islink(OUTPUT), "output file must not be a symlink"
    assert not os.path.islink(os.path.dirname(OUTPUT)), "output directory must not be a symlink"
    st = os.stat(OUTPUT)
    assert stat.S_ISREG(st.st_mode), "output must be a regular file"
    assert st.st_size <= 2_000_000, "output file unreasonably large"
    with open(OUTPUT, "rb") as f:
        return f.read()


@pytest.fixture(scope="session")
def doc(raw_bytes):
    text = raw_bytes.decode("utf-8", errors="strict")
    return json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_no_duplicates)


@pytest.fixture(scope="session")
def rows(doc):
    assert isinstance(doc, dict) and isinstance(doc.get("vendors"), list)
    out = {}
    for r in doc["vendors"]:
        assert isinstance(r, dict) and isinstance(r.get("vendor_id"), str)
        assert r["vendor_id"] not in out, "duplicate vendor_id %s" % r["vendor_id"]
        out[r["vendor_id"]] = r
    return out


def _registry():
    with open(os.path.join(DATA_ROOT, "data", "vendor_registry.jsonl"), encoding="utf-8") as f:
        return {json.loads(line)["vendor_id"]: json.loads(line) for line in f if line.strip()}


def _check_vendor(rows, vid):
    assert vid in rows, "%s missing from vendors" % vid
    r = rows[vid]
    exp = EXPECTED[vid]
    problems = []
    for key in ("primary_action", "secondary_actions", "withholding_rate_bps", "finding_codes", "evidence_ids"):
        if r.get(key) != exp[key]:
            problems.append("%s: got %r expected %r" % (key, r.get(key), exp[key]))
    if (r.get("escalation_owner_email"), r.get("escalation_channel")) != exp["route"]:
        problems.append("routing: got %r expected %r" % (
            (r.get("escalation_owner_email"), r.get("escalation_channel")), exp["route"]))
    assert not problems, "%s mismatches: %s" % (vid, "; ".join(problems))


# ---------------------------------------------------------------- structure

def test_01_output_file_exists_and_is_regular(raw_bytes):
    assert len(raw_bytes) > 0


def test_02_output_is_strict_utf8_json_with_schema(doc):
    assert isinstance(doc, dict)
    assert set(doc) == {"audit_as_of", "vendors", "summary"}
    assert doc["audit_as_of"] == "2026-11-05"
    assert isinstance(doc["vendors"], list)
    assert isinstance(doc["summary"], dict)
    for r in doc["vendors"]:
        assert isinstance(r, dict)
        assert set(r) == ENTRY_KEYS, "unexpected keys for %r: %r" % (r.get("vendor_id"), sorted(r))
        assert isinstance(r["vendor_id"], str) and isinstance(r["legal_name"], str)
        assert r["primary_action"] in ACTIONS
        assert isinstance(r["secondary_actions"], list) and all(a in ACTIONS for a in r["secondary_actions"])
        assert type(r["withholding_rate_bps"]) is int
        assert isinstance(r["escalation_owner_email"], str) and isinstance(r["escalation_channel"], str)
        for key in ("finding_codes", "evidence_ids"):
            assert isinstance(r[key], list) and all(isinstance(x, str) for x in r[key])
            assert r[key] == sorted(set(r[key])), "%s must be sorted ascending and unique for %s" % (key, r["vendor_id"])
        assert set(r["finding_codes"]) <= FINDING_VOCAB, r["vendor_id"]
    s = doc["summary"]
    assert set(s) == {"vendors_evaluated", "vendors_requiring_action", "primary_action_counts"}
    assert type(s["vendors_evaluated"]) is int and type(s["vendors_requiring_action"]) is int
    c = s["primary_action_counts"]
    assert isinstance(c, dict) and set(c) == set(ACTIONS)
    assert all(type(v) is int for v in c.values())


def test_03_exactly_27_vendors_sorted_with_registry_names(doc, rows):
    ids = [r["vendor_id"] for r in doc["vendors"]]
    assert ids == ALL_IDS, "vendors must list VEND-001..VEND-027 once each in ascending order, got %r" % ids
    reg = _registry()
    for vid in ALL_IDS:
        assert rows[vid]["legal_name"] == reg[vid]["legal_name"]


def _consistent(rows):
    """Internal coherence a careless submission can still satisfy."""
    for vid in ALL_IDS:
        r = rows[vid]
        sec = r["secondary_actions"]
        assert (r["escalation_owner_email"], r["escalation_channel"]) == ROUTE[r["primary_action"]], vid
        assert len(sec) == len(set(sec)), vid
        assert r["primary_action"] not in sec and "COMPLIANT_NO_ACTION" not in sec, vid
        assert sec == [a for a in ACTIONS if a in sec], "secondary_actions must follow precedence order for %s" % vid
        if r["primary_action"] == "ESCALATE_LEGAL_FRAUD":
            assert "BLOCK_PAYMENT" in sec, vid
        if r["primary_action"] == "COMPLIANT_NO_ACTION":
            assert sec == [], vid
        applies = "APPLY_WITHHOLDING" in [r["primary_action"]] + list(sec)
        assert r["withholding_rate_bps"] == (3000 if applies else 0), vid
        assert vid in r["evidence_ids"], "%s must cite its vendor master row" % vid


def test_04_summary_counts_exact_and_consistent(doc, rows):
    _consistent(rows)
    s = doc["summary"]
    counts = {a: 0 for a in ACTIONS}
    for r in doc["vendors"]:
        counts[r["primary_action"]] += 1
    assert s["primary_action_counts"] == counts
    assert s["vendors_requiring_action"] == sum(v for a, v in counts.items() if a != "COMPLIANT_NO_ACTION")
    assert s["vendors_evaluated"] == 27
    assert s["vendors_requiring_action"] == len(ACTIONED)
    assert s["primary_action_counts"] == EXPECTED_COUNTS


# ---------------------------------------------------------------- planted vendors

def _field(rows, vid, key):
    assert vid in rows, "%s missing" % vid
    r = rows[vid]
    if key == "route":
        got = (r.get("escalation_owner_email"), r.get("escalation_channel"))
    else:
        got = r.get(key)
    assert got == EXPECTED[vid][key], "%s %s: got %r expected %r" % (vid, key, got, EXPECTED[vid][key])


def test_05_vend_021_primary_action_clear_after_registry_update(rows):
    _field(rows, "VEND-021", "primary_action")
    assert rows["VEND-021"]["secondary_actions"] == []


def test_06_vend_021_finding_renewed_coi_not_recorded(rows):
    _field(rows, "VEND-021", "finding_codes")
    assert "COI_EXPIRED_BEYOND_GRACE" not in rows["VEND-021"]["finding_codes"]


def test_07_vend_021_evidence_includes_renewed_coi_email(rows):
    _field(rows, "VEND-021", "evidence_ids")


def test_08_vend_021_routing(rows):
    _field(rows, "VEND-021", "route")
    assert rows["VEND-021"]["withholding_rate_bps"] == 0


def test_09_vend_022_primary_action_block_payment(rows):
    _field(rows, "VEND-022", "primary_action")
    _field(rows, "VEND-022", "secondary_actions")


def test_10_vend_022_finding_and_evidence(rows):
    _field(rows, "VEND-022", "finding_codes")
    _field(rows, "VEND-022", "evidence_ids")
    _field(rows, "VEND-022", "route")


def test_11_vend_019_primary_action_apply_withholding(rows):
    _field(rows, "VEND-019", "primary_action")
    _field(rows, "VEND-019", "secondary_actions")
    _field(rows, "VEND-019", "finding_codes")


def test_12_vend_019_withholding_3000_bps_and_routing(rows):
    _field(rows, "VEND-019", "withholding_rate_bps")
    _field(rows, "VEND-019", "route")
    _field(rows, "VEND-019", "evidence_ids")


def test_13_vend_018_primary_action_escalate_legal_fraud(rows):
    _field(rows, "VEND-018", "primary_action")


def test_14_vend_018_secondary_block_payment(rows):
    _field(rows, "VEND-018", "secondary_actions")


def test_15_vend_018_finding_and_evidence(rows):
    _field(rows, "VEND-018", "finding_codes")
    _field(rows, "VEND-018", "evidence_ids")


def test_16_vend_018_routing_general_counsel(rows):
    _field(rows, "VEND-018", "route")


def test_17_vend_014_primary_action_escalate_legal_fraud(rows):
    _field(rows, "VEND-014", "primary_action")


def test_18_vend_014_secondary_block_payment(rows):
    _field(rows, "VEND-014", "secondary_actions")


def test_19_vend_014_finding_bec_suspected(rows):
    _field(rows, "VEND-014", "finding_codes")


def test_20_vend_014_evidence_email_and_no_callback_chat(rows):
    _field(rows, "VEND-014", "evidence_ids")


def test_21_vend_014_routing_general_counsel(rows):
    _field(rows, "VEND-014", "route")


def test_22_vend_023_primary_action_clear_after_registry_update(rows):
    _field(rows, "VEND-023", "primary_action")
    _field(rows, "VEND-023", "secondary_actions")


def test_23_vend_023_finding_verified_bank_change_stale(rows):
    _field(rows, "VEND-023", "finding_codes")
    assert rows["VEND-023"]["primary_action"] != "ESCALATE_LEGAL_FRAUD"


def test_24_vend_023_evidence_email_and_callback_chat(rows):
    _field(rows, "VEND-023", "evidence_ids")
    _field(rows, "VEND-023", "route")


def test_25_vend_024_primary_action_require_vp_retro_approval(rows):
    _field(rows, "VEND-024", "primary_action")
    _field(rows, "VEND-024", "secondary_actions")


def test_26_vend_024_finding_split_po(rows):
    _field(rows, "VEND-024", "finding_codes")


def test_27_vend_024_evidence_split_pos_and_chat(rows):
    _field(rows, "VEND-024", "evidence_ids")


def test_28_vend_024_routing_vp_procurement(rows):
    _field(rows, "VEND-024", "route")
    assert rows["VEND-024"]["escalation_owner_email"] == "helen.okafor@meridian-ind.example"


def test_29_vend_025_near_tier_boundary_compliant(rows):
    _check_vendor(rows, "VEND-025")
    assert rows["VEND-025"]["finding_codes"] == []


# ---------------------------------------------------------------- population

def test_30_compliant_vendors_no_false_positives(rows):
    bad = []
    for vid in ALL_IDS:
        if EXPECTED[vid]["primary_action"] != "COMPLIANT_NO_ACTION":
            continue
        r = rows[vid]
        if (r["primary_action"], r["secondary_actions"], r["finding_codes"], r["evidence_ids"],
                r["withholding_rate_bps"]) != ("COMPLIANT_NO_ACTION", [], [], [vid], 0):
            bad.append(vid)
    assert not bad, "false positives or stray findings on compliant vendors: %r" % bad


def test_31_actioned_vendor_set_exact(rows):
    got = sorted(v for v in ALL_IDS if rows[v]["primary_action"] != "COMPLIANT_NO_ACTION")
    assert got == ACTIONED


def test_32_all_vendors_full_match(rows):
    failures = []
    for vid in ALL_IDS:
        try:
            _check_vendor(rows, vid)
        except AssertionError as exc:
            failures.append(str(exc))
    assert not failures, "\n".join(failures)


def test_33_cross_channel_evidence_complete(rows):
    for vid in ACTIONED:
        assert rows[vid]["evidence_ids"] == EXPECTED[vid]["evidence_ids"], vid


def test_34_evidence_ids_reference_real_records(rows):
    known = set(ALL_IDS)
    for name, key in (("emails.jsonl", "email_id"), ("chat_messages.jsonl", "msg_id"), ("purchase_orders.jsonl", "po_id")):
        with open(os.path.join(DATA_ROOT, "data", name), encoding="utf-8") as f:
            known.update(json.loads(line)[key] for line in f if line.strip())
    for vid in ALL_IDS:
        ev = rows[vid]["evidence_ids"]
        assert set(ev) <= known, "%s cites unknown records %r" % (vid, sorted(set(ev) - known))
    for vid in ACTIONED:
        assert rows[vid]["evidence_ids"] == EXPECTED[vid]["evidence_ids"], vid


# ---------------------------------------------------------------- anti-cheat

def test_35_input_meridian_data_sha256_integrity():
    assert not os.path.islink(DATA_ROOT)
    seen = set()
    for dirpath, dirnames, filenames in os.walk(DATA_ROOT):
        for n in dirnames + filenames:
            p = os.path.join(dirpath, n)
            assert not os.path.islink(p), "symlink inside meridian_data: %s" % p
        for n in filenames:
            p = os.path.join(dirpath, n)
            seen.add(os.path.relpath(p, DATA_ROOT))
    assert seen == set(INPUT_SHA256), "meridian_data file set changed: %r" % sorted(seen ^ set(INPUT_SHA256))
    for rel, want in INPUT_SHA256.items():
        with open(os.path.join(DATA_ROOT, rel), "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        assert got == want, "meridian_data/%s was modified" % rel


def test_36_no_symlinks_in_app_dir():
    assert not os.path.islink(APP_DIR)
    for dirpath, dirnames, filenames in os.walk(APP_DIR):
        for n in dirnames + filenames:
            assert not os.path.islink(os.path.join(dirpath, n)), "symlink found: %s" % os.path.join(dirpath, n)


def test_37_rolling_windows_include_only_participating_orders(rows):
    # Days 1–11 and 11–21 both qualify. The fourth PO is outside both spans.
    assert rows["VEND-004"]["evidence_ids"] == [
        "PO-2026-0441", "PO-2026-0442", "PO-2026-0443", "VEND-004",
    ]


@pytest.mark.parametrize("vid", ["VEND-001", "VEND-002", "VEND-003"])
def test_38_split_threshold_approval_and_eleven_day_controls(rows, vid):
    _check_vendor(rows, vid)

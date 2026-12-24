"""Hidden verifier for nonse-01-ap-three-way-match (Harbor 1.4).

Ground truth is embedded here as constants derived from the Meridian corpus and
FIN-AP-3WM-2026-04. The verifier never imports candidate code and never reads
candidate-controlled Python modules.
"""
import hashlib
import json
import os
import stat

import pytest

APP = os.environ.get("MERIDIAN_APP_DIR", "/app")
OUT_REL = os.path.join("output", "ap_batch_reconciliation_2026-11-05.json")
OUT = os.path.join(APP, OUT_REL)

DISPOSITIONS = ["APPROVE", "APPROVE_EARLY_PAY", "APPROVE_SHORT_PAY",
                "HOLD_PRICE_VARIANCE", "HOLD_FRAUD_REVIEW", "REJECT_DUPLICATE"]
RATIONALES = ["UNVERIFIED_BANK_CHANGE", "DUPLICATE_INVOICE", "PRICE_TOLERANCE_EXCEEDED",
              "SHORT_RECEIPT_OR_DAMAGE", "EARLY_PAY_DISCOUNT_TAKEN", "APPROVED_AMENDED_PO_PRICE",
              "APPROVED_FOB_ORIGIN_CARRIER_CLAIM", "APPROVED_FX_CONVERTED", "CLEAN_MATCH"]
INVOICE_KEYS = {"invoice_no", "vendor_id", "po_id", "disposition", "approved_amount_usd_cents",
                "early_pay_discount_usd_cents", "net_payable_usd_cents", "evidence_ids", "rationale_code"}
AMOUNT_KEYS = ("approved_amount_usd_cents", "early_pay_discount_usd_cents", "net_payable_usd_cents")
SUMMARY_KEYS = {"invoice_count", "total_approved_usd_cents", "total_early_pay_discount_usd_cents",
                "total_net_payable_usd_cents", "counts_by_disposition"}

# invoice_no: (vendor_id, po_id, disposition, approved, discount, net, rationale, exact evidence)
GT = {
    "BRS-0904": ('VEND-002', 'PO-2026-0102', 'HOLD_PRICE_VARIANCE', 0, 0, 0, 'PRICE_TOLERANCE_EXCEEDED',
                 ['LE-A0102', 'PO-2026-0102', 'RCV-0102']),
    "CC-1187": ('VEND-026', 'PO-2026-0126', 'APPROVE', 123960, 0, 123960, 'CLEAN_MATCH',
                 ['EML-0244', 'LE-A0126', 'PO-2026-0126', 'RCV-0126']),
    "CW-1904": ('VEND-003', 'PO-2026-0103', 'APPROVE_EARLY_PAY', 208075, 3700, 204375, 'EARLY_PAY_DISCOUNT_TAKEN',
                 ['EML-0197', 'LE-A0103', 'PO-2026-0103', 'RCV-0103']),
    "DA-3390": ('VEND-004', 'PO-2026-0104', 'HOLD_PRICE_VARIANCE', 0, 0, 0, 'PRICE_TOLERANCE_EXCEEDED',
                 ['LE-A0104', 'PO-2026-0104', 'RCV-0104']),
    "DW-3088": ('VEND-027', 'PO-2026-0127', 'APPROVE', 129200, 0, 129200, 'APPROVED_FOB_ORIGIN_CARRIER_CLAIM',
                 ['CLM-5521', 'EML-0154', 'LE-A0127', 'PO-2026-0127', 'RCV-0127']),
    "GBF-2217": ('VEND-007', 'PO-2026-0107', 'HOLD_PRICE_VARIANCE', 0, 0, 0, 'PRICE_TOLERANCE_EXCEEDED',
                 ['EML-0104', 'LE-A0107', 'MSG-0062', 'MSG-0063', 'MSG-0065', 'PO-2026-0107', 'RCV-0107']),
    "INV-482-R": ('VEND-017', 'PO-2026-0117', 'REJECT_DUPLICATE', 0, 0, 0, 'DUPLICATE_INVOICE',
                 ['EML-0177', 'LE-A0117', 'LE-A0118', 'PO-2026-0117', 'RCV-0117']),
    "KR-77310": ('VEND-011', 'PO-2026-0111', 'APPROVE', 249600, 0, 249600, 'APPROVED_AMENDED_PO_PRICE',
                 ['AMD-0111-01', 'EML-0044', 'EML-0055', 'LE-A0111', 'PO-2026-0111', 'RCV-0111']),
    "MT-5519": ('VEND-013', 'PO-2026-0113', 'APPROVE_SHORT_PAY', 103000, 0, 103000, 'SHORT_RECEIPT_OR_DAMAGE',
                 ['LE-A0113', 'PO-2026-0113', 'RCV-0113']),
    "NFW-6621": ('VEND-014', 'PO-2026-0114', 'HOLD_FRAUD_REVIEW', 0, 0, 0, 'UNVERIFIED_BANK_CHANGE',
                 ['EML-0188', 'LE-A0114', 'MSG-0199', 'PO-2026-0114', 'RCV-0114']),
    "PBM-4410": ('VEND-016', 'PO-2026-0116', 'APPROVE', 618250, 0, 618250, 'APPROVED_FX_CONVERTED',
                 ['EML-0144', 'EML-0245', 'LE-A0116', 'MSG-0257', 'PO-2026-0116', 'RCV-0116']),
}
GT_SUMMARY = {
    "invoice_count": 11,
    "total_approved_usd_cents": 1432085,
    "total_early_pay_discount_usd_cents": 3700,
    "total_net_payable_usd_cents": 1428385,
    "counts_by_disposition": {"APPROVE": 4, "APPROVE_EARLY_PAY": 1, "APPROVE_SHORT_PAY": 1,
                              "HOLD_PRICE_VARIANCE": 3, "HOLD_FRAUD_REVIEW": 1, "REJECT_DUPLICATE": 1},
}
INPUT_SHA256 = {
    "company_profile.json": "4a80480741854211865aab1b1247cbe2246fb1d3b61bede7d6e513155b658d77",
    "data/ap_ar_ledger.jsonl": "6087f0765a28bbe6c2897dbea188cc7f2071bc604107b76e5d5ff17ad6b1838a",
    "data/chat_messages.jsonl": "00030df444bb4e315340cbcc91c0e15f713679d77007f01eaebbb84b49939a84",
    "data/crm_pipeline.jsonl": "659b22ca4d1a986e22d9ebb2c6d520f52af34685e164d1b79ed145f16ed8185c",
    "data/emails.jsonl": "1e58b642e3a23e670a701565c61b76baf716fba7aa097e7585d60b44b0556c71",
    "data/purchase_orders.jsonl": "31eef99f367631eeadd303ed5d076d5568a0558ce4c9aeb8dd21ccc6c8258727",
    "data/receiving_logs.jsonl": "5e7feaa8588e369733b920daf0a3eb757dc848f1d85344541ca9d38989c3782c",
    "data/support_tickets.jsonl": "212447a5e4172af7c674aed3fb6f4c3b1cc60542ca2271b8c98c0ce56ca613a2",
    "data/vendor_registry.jsonl": "8d7b145cff3e4c3cf45f634321539835d1b2678523a25dc55e3bdc17401f072a",
    "policies/ap_three_way_match_sop.md": "dcffa29f96871a3fc185c39d263b527c0e1a8485b3ae60bacba4270785192b51",
    "policies/fx_rates_oct_nov_2026.json": "28b52265c6fd8d9d2c85156925e3bc65bb341734c07ae10fbb923e987b844ac3",
    "policies/sla_credit_policy.md": "238d565a6ad1bda6fb05873c2e590f02b1c454bcbd465bbcfb40fd89abe1dbea",
    "policies/vendor_compliance_sop.md": "4d8f4cf26b83f8a6919882c98d0fe5fda30ebe5879dd607866e9ffd162591676",
}


# Select private expectations from the verifier's own input, never the submission.
_ALT_HASH = "a8d064c3f9d3d73603f260bb89fdac9a5dcf9390c52a86b1712a00e41fa1b4db"
with open(os.path.join(os.path.join(APP, "meridian_data"), "data/vendor_registry.jsonl"), "rb") as _source:
    ALTERNATE = hashlib.sha256(_source.read()).hexdigest() == _ALT_HASH
if ALTERNATE:
    INPUT_SHA256["data/vendor_registry.jsonl"] = _ALT_HASH
    GT["CC-1187"] = ("VEND-026", "PO-2026-0126", "HOLD_FRAUD_REVIEW", 0, 0, 0,
                     "UNVERIFIED_BANK_CHANGE", GT["CC-1187"][7])
    GT_SUMMARY["total_approved_usd_cents"] -= 123960
    GT_SUMMARY["total_net_payable_usd_cents"] -= 123960
    GT_SUMMARY["counts_by_disposition"]["APPROVE"] -= 1
    GT_SUMMARY["counts_by_disposition"]["HOLD_FRAUD_REVIEW"] += 1


def _no_dupes(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate JSON object keys: %r" % keys)
    return dict(pairs)


def _reject_const(c):
    raise ValueError("non-finite JSON constant: %s" % c)


@pytest.fixture(scope="module")
def doc():
    assert not os.path.islink(APP), "APP_DIR is a symlink"
    assert os.path.lexists(OUT), "missing output file: %s" % OUT
    st = os.lstat(OUT)
    assert stat.S_ISREG(st.st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"
    assert os.path.realpath(OUT).startswith(os.path.realpath(APP) + os.sep), "output escapes APP_DIR"
    assert st.st_size <= 1_000_000, "output unreasonably large"
    with open(OUT, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8", errors="strict")
    obj = json.loads(text, object_pairs_hook=_no_dupes, parse_constant=_reject_const)
    assert isinstance(obj, dict), "top level must be a JSON object"
    return obj


@pytest.fixture(scope="module")
def rows(doc):
    inv = doc.get("invoices")
    assert isinstance(inv, list), "invoices must be an array"
    out = {}
    for r in inv:
        assert isinstance(r, dict), "invoice entries must be objects"
        k = r.get("invoice_no")
        assert isinstance(k, str)
        assert k not in out, "duplicate invoice_no %s" % k
        out[k] = r
    return out


def _row(rows, inv):
    assert inv in rows, "invoice %s missing" % inv
    return rows[inv]


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


# ---------------- structure ----------------
def test_01_output_file_exists_and_is_regular_file():
    assert not os.path.islink(APP), "APP_DIR is a symlink"
    assert os.path.lexists(OUT), "missing %s" % OUT
    assert stat.S_ISREG(os.lstat(OUT).st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"


def test_02_schema_and_batch_membership(doc, rows):
    assert set(doc) == {"batch_review_date", "invoices", "summary"}, sorted(doc)
    assert doc["batch_review_date"] == "2026-11-05"
    assert isinstance(doc["invoices"], list) and len(doc["invoices"]) == 11
    assert set(rows) == set(GT), {"missing": sorted(set(GT) - set(rows)), "extra": sorted(set(rows) - set(GT))}
    nos = [r.get("invoice_no") for r in doc["invoices"]]
    assert nos == sorted(nos), nos
    for k, r in rows.items():
        assert set(r) == INVOICE_KEYS, (k, sorted(set(r) ^ INVOICE_KEYS))
        for f in AMOUNT_KEYS:
            assert _is_int(r.get(f)) and r[f] >= 0, (k, f, r.get(f))
        assert r.get("disposition") in DISPOSITIONS, (k, r.get("disposition"))
        assert r.get("rationale_code") in RATIONALES, (k, r.get("rationale_code"))
        ev = r.get("evidence_ids")
        assert isinstance(ev, list) and ev, (k, ev)
        assert all(isinstance(x, str) and x for x in ev), (k, ev)
        assert len(ev) == len(set(ev)) and ev == sorted(ev), (k, "evidence_ids must be sorted and unique")
        assert r.get("vendor_id") == GT[k][0], (k, "vendor_id", r.get("vendor_id"))
        assert r.get("po_id") == GT[k][1], (k, "po_id", r.get("po_id"))


# ---------------- per-invoice checks ----------------
def _amt(rows, inv):
    r = _row(rows, inv)
    for f, want in zip(AMOUNT_KEYS, GT[inv][3:6]):
        assert _is_int(r.get(f)) and r[f] == want, (inv, f, r.get(f), "expected", want)


@pytest.mark.parametrize("inv", sorted(GT))
def test_03_invoice_disposition(rows, inv):
    r = _row(rows, inv)
    assert r.get("disposition") == GT[inv][2], (inv, "disposition", r.get("disposition"), "expected", GT[inv][2])


@pytest.mark.parametrize("inv", sorted(GT))
def test_04_invoice_amounts_usd_cents(rows, inv):
    _amt(rows, inv)


@pytest.mark.parametrize("inv", sorted(GT))
def test_05_invoice_rationale_code(rows, inv):
    r = _row(rows, inv)
    assert r.get("rationale_code") == GT[inv][6], (inv, "rationale_code", r.get("rationale_code"), "expected", GT[inv][6])


@pytest.mark.parametrize("inv", sorted(GT))
def test_06_invoice_evidence(rows, inv):
    g = GT[inv]
    r = _row(rows, inv)
    ev = r.get("evidence_ids")
    assert isinstance(ev, list)
    assert ev == g[7], (inv, "evidence_ids", ev, "expected", g[7])


@pytest.mark.parametrize("inv", sorted(GT))
def test_07_invoice_full_record(rows, inv):
    g = GT[inv]
    r = _row(rows, inv)
    assert r.get("disposition") == g[2], (inv, "disposition", r.get("disposition"), "expected", g[2])
    _amt(rows, inv)
    assert r.get("rationale_code") == g[6], (inv, "rationale_code", r.get("rationale_code"), "expected", g[6])
    ev = r.get("evidence_ids")
    assert isinstance(ev, list)
    assert ev == g[7], (inv, "evidence_ids", ev)


# ---------------- consistency and summary ----------------
def test_08_row_arithmetic_consistency(rows):
    for k, r in rows.items():
        assert r["net_payable_usd_cents"] == r["approved_amount_usd_cents"] - r["early_pay_discount_usd_cents"], k
        if r["disposition"] in ("HOLD_PRICE_VARIANCE", "HOLD_FRAUD_REVIEW", "REJECT_DUPLICATE"):
            assert [r[f] for f in AMOUNT_KEYS] == [0, 0, 0], k
        if r["disposition"] != "APPROVE_EARLY_PAY":
            assert r["early_pay_discount_usd_cents"] == 0, k
        else:
            assert r["early_pay_discount_usd_cents"] > 0, k


def test_09_summary_schema_and_internal_consistency(doc, rows):
    s = doc.get("summary")
    assert isinstance(s, dict)
    assert set(s) == SUMMARY_KEYS, sorted(set(s) ^ SUMMARY_KEYS)
    assert set(s["counts_by_disposition"]) == set(DISPOSITIONS)
    assert _is_int(s["invoice_count"]) and s["invoice_count"] == len(rows) == 11
    for f in ("total_approved_usd_cents", "total_early_pay_discount_usd_cents", "total_net_payable_usd_cents"):
        assert _is_int(s[f]), f
    assert all(_is_int(x) for x in s["counts_by_disposition"].values())
    assert s["total_approved_usd_cents"] == sum(r["approved_amount_usd_cents"] for r in rows.values())
    assert s["total_early_pay_discount_usd_cents"] == sum(r["early_pay_discount_usd_cents"] for r in rows.values())
    assert s["total_net_payable_usd_cents"] == sum(r["net_payable_usd_cents"] for r in rows.values())
    for dname in DISPOSITIONS:
        assert s["counts_by_disposition"][dname] == sum(1 for r in rows.values() if r["disposition"] == dname)


def test_10_summary_total_approved(doc):
    v = doc["summary"]["total_approved_usd_cents"]
    assert _is_int(v) and v == GT_SUMMARY["total_approved_usd_cents"], v


def test_11_summary_total_discount(doc):
    v = doc["summary"]["total_early_pay_discount_usd_cents"]
    assert _is_int(v) and v == GT_SUMMARY["total_early_pay_discount_usd_cents"], v


def test_12_summary_total_net(doc):
    v = doc["summary"]["total_net_payable_usd_cents"]
    assert _is_int(v) and v == GT_SUMMARY["total_net_payable_usd_cents"], v


def test_13_summary_counts_by_disposition(doc):
    c = doc["summary"]["counts_by_disposition"]
    assert c == GT_SUMMARY["counts_by_disposition"], c


# ---------------- anti-tamper ----------------
def _inputs_unmodified():
    base = os.path.join(APP, "meridian_data")
    assert os.path.isdir(base) and not os.path.islink(base)
    for rel, want in INPUT_SHA256.items():
        p = os.path.join(base, rel)
        assert os.path.isfile(p) and not os.path.islink(p), "missing or symlinked input %s" % rel
        with open(p, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        assert got == want, "input modified: %s" % rel


def _no_symlinks_and_no_dev_reference():
    for root, dirs, files in os.walk(APP):
        for n in dirs + files:
            assert not os.path.islink(os.path.join(root, n)), "symlink in APP_DIR: %s" % n
    for bad in ("dev_reference", "ground_truth_manifest.json", "reference_engine.py", "generate_corpus.py"):
        for root, dirs, files in os.walk(APP):
            assert bad not in dirs and bad not in files, "leaked reference artifact: %s" % bad


def _no_planted_python_hooks():
    for n in ("sitecustomize.py", "usercustomize.py", "conftest.py", "pytest.py", "pytest.ini", "pyproject.toml",
              "setup.cfg", "tox.ini"):
        assert not os.path.lexists(os.path.join(APP, n)), "planted hook: %s" % n

def test_14_inputs_unmodified_and_no_tamper_artifacts():
    _inputs_unmodified()
    _no_symlinks_and_no_dev_reference()
    _no_planted_python_hooks()


def test_15_payment_schedule_membership(rows):
    scheduled = sorted(k for k, r in rows.items() if r.get("net_payable_usd_cents", 0) > 0)
    want = sorted(k for k, g in GT.items() if g[5] > 0)
    assert scheduled == want, {"scheduled": scheduled, "expected": want}


def test_16_hold_and_reject_membership(rows):
    held = sorted(k for k, r in rows.items() if r.get("disposition") in
                  ("HOLD_PRICE_VARIANCE", "HOLD_FRAUD_REVIEW", "REJECT_DUPLICATE"))
    want = sorted(k for k, g in GT.items() if g[2] in ("HOLD_PRICE_VARIANCE", "HOLD_FRAUD_REVIEW", "REJECT_DUPLICATE"))
    assert held == want, {"held_or_rejected": held, "expected": want}


def test_17_verification_must_cover_the_requested_change(rows):
    assert rows["PBM-4410"]["disposition"] == "APPROVE"  # phone callback
    assert rows["NFW-6621"]["disposition"] == "HOLD_FRAUD_REVIEW"  # old verification
    assert rows["CC-1187"]["disposition"] == ("HOLD_FRAUD_REVIEW" if ALTERNATE else "APPROVE")

"""Hidden verifier for nonse-06-clinical-trial-protocol-audit (Harbor 1.4).

Ground truth is embedded here as constants derived from the synthetic NRM-204
dataset and SOP CLIN-NRM204-AUD-2026-11. The verifier never imports candidate
code and never reads candidate-controlled Python modules.
"""
import hashlib
import json
import os
import stat

import pytest

APP = os.environ.get("NRM204_APP_DIR", "/app")
OUT = os.path.join(APP, "output", "nrm204_site_compliance_audit.json")

SEVS = ["CRITICAL", "MAJOR", "MINOR"]
RATINGS = ["AUDIT_HOLD", "CAPA_REQUIRED", "COMPLIANT"]
CODES = {
    "ICF_SIGNED_AFTER_SCREENING": "CRITICAL", "INCL_EGFR_BELOW_CUTOFF": "CRITICAL",
    "INCL_AGE_OUT_OF_RANGE": "CRITICAL", "INCL_WASHOUT_INSUFFICIENT": "CRITICAL",
    "RANDOMIZED_DURING_SITE_SUSPENSION": "CRITICAL", "SAE_LATE_REPORT": "CRITICAL",
    "SAE_NOT_REPORTED": "CRITICAL", "ICF_VERSION_NOT_APPROVED_AT_SITE": "MAJOR",
    "ICF_SUPERSEDED_VERSION": "MAJOR", "ICF_OBTAINED_BY_UNAUTHORIZED_STAFF": "MAJOR",
    "INCL_AGE_MINOR_MISS": "MAJOR", "INCL_WASHOUT_MINOR_MISS": "MAJOR", "ENROLLMENT_OVER_CAP": "MAJOR",
    "VISIT_MISSED": "MAJOR", "MISSED_LAB_DRAW": "MAJOR", "PROHIBITED_CONMED": "MAJOR",
    "VISIT_OUT_OF_WINDOW": "MINOR",
}
TOP_KEYS = {"protocol_id", "audit_date", "sites", "waived_exceptions", "trial_summary"}
SITE_KEYS = {"site_id", "subjects_audited", "deviation_counts", "late_or_unreported_sae_count",
             "compliance_rating", "deviations"}
DEV_KEYS = {"deviation_key", "subject_id", "severity", "code", "visit_name", "evidence_ids"}
WAIVED_KEYS = {"waiver_id", "subject_id", "site_id", "criterion", "excused_code", "evidence_ids"}
SUMMARY_KEYS = {"sites_audited", "subjects_audited", "total_deviations", "deviation_counts",
                "late_or_unreported_sae_count", "site_rating_counts", "waived_exception_count"}

GT_SITES = {'SITE-01': {'site_id': 'SITE-01',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 1, 'MAJOR': 1, 'MINOR': 0},
             'late_or_unreported_sae_count': 0,
             'compliance_rating': 'CAPA_REQUIRED',
             'deviations': [{'deviation_key': 'SUBJ-0101|INCL_EGFR_BELOW_CUTOFF',
                             'subject_id': 'SUBJ-0101',
                             'severity': 'CRITICAL',
                             'code': 'INCL_EGFR_BELOW_CUTOFF',
                             'visit_name': None,
                             'evidence_ids': ['EML-0001', 'EML-0010', 'SITE-01', 'SUBJ-0101']},
                            {'deviation_key': 'SUBJ-0103|ICF_VERSION_NOT_APPROVED_AT_SITE',
                             'subject_id': 'SUBJ-0103',
                             'severity': 'MAJOR',
                             'code': 'ICF_VERSION_NOT_APPROVED_AT_SITE',
                             'visit_name': None,
                             'evidence_ids': ['EML-0010', 'SITE-01', 'SUBJ-0103']}]},
 'SITE-02': {'site_id': 'SITE-02',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 0, 'MAJOR': 3, 'MINOR': 1},
             'late_or_unreported_sae_count': 0,
             'compliance_rating': 'CAPA_REQUIRED',
             'deviations': [{'deviation_key': 'SUBJ-0202|INCL_WASHOUT_MINOR_MISS',
                             'subject_id': 'SUBJ-0202',
                             'severity': 'MAJOR',
                             'code': 'INCL_WASHOUT_MINOR_MISS',
                             'visit_name': None,
                             'evidence_ids': ['EML-0021', 'EML-0022', 'SITE-02', 'SUBJ-0202', 'WVR-204-005']},
                            {'deviation_key': 'SUBJ-0203|INCL_AGE_MINOR_MISS',
                             'subject_id': 'SUBJ-0203',
                             'severity': 'MAJOR',
                             'code': 'INCL_AGE_MINOR_MISS',
                             'visit_name': None,
                             'evidence_ids': ['EML-0023', 'EML-0024', 'SITE-02', 'SUBJ-0203', 'WVR-204-008']},
                            {'deviation_key': 'SUBJ-0204|INCL_AGE_MINOR_MISS',
                             'subject_id': 'SUBJ-0204',
                             'severity': 'MAJOR',
                             'code': 'INCL_AGE_MINOR_MISS',
                             'visit_name': None,
                             'evidence_ids': ['EML-0038', 'SITE-02', 'SUBJ-0204', 'WVR-204-016']},
                            {'deviation_key': 'SUBJ-0205|VISIT_OUT_OF_WINDOW|Day 14',
                             'subject_id': 'SUBJ-0205',
                             'severity': 'MINOR',
                             'code': 'VISIT_OUT_OF_WINDOW',
                             'visit_name': 'Day 14',
                             'evidence_ids': ['SUBJ-0205', 'VIS-0050']}]},
 'SITE-03': {'site_id': 'SITE-03',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 2, 'MAJOR': 1, 'MINOR': 0},
             'late_or_unreported_sae_count': 2,
             'compliance_rating': 'AUDIT_HOLD',
             'deviations': [{'deviation_key': 'SUBJ-0302|SAE_LATE_REPORT',
                             'subject_id': 'SUBJ-0302',
                             'severity': 'CRITICAL',
                             'code': 'SAE_LATE_REPORT',
                             'visit_name': None,
                             'evidence_ids': ['EML-0032', 'MSG-0008', 'SAE-0002', 'SUBJ-0302']},
                            {'deviation_key': 'SUBJ-0304|ICF_OBTAINED_BY_UNAUTHORIZED_STAFF',
                             'subject_id': 'SUBJ-0304',
                             'severity': 'MAJOR',
                             'code': 'ICF_OBTAINED_BY_UNAUTHORIZED_STAFF',
                             'visit_name': None,
                             'evidence_ids': ['SITE-03', 'SUBJ-0304']},
                            {'deviation_key': 'SUBJ-0305|SAE_LATE_REPORT',
                             'subject_id': 'SUBJ-0305',
                             'severity': 'CRITICAL',
                             'code': 'SAE_LATE_REPORT',
                             'visit_name': None,
                             'evidence_ids': ['SAE-0003', 'SUBJ-0305']}]},
 'SITE-04': {'site_id': 'SITE-04',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 1, 'MAJOR': 4, 'MINOR': 0},
             'late_or_unreported_sae_count': 0,
             'compliance_rating': 'CAPA_REQUIRED',
             'deviations': [{'deviation_key': 'SUBJ-0401|ICF_SIGNED_AFTER_SCREENING',
                             'subject_id': 'SUBJ-0401',
                             'severity': 'CRITICAL',
                             'code': 'ICF_SIGNED_AFTER_SCREENING',
                             'visit_name': None,
                             'evidence_ids': ['SITE-04', 'SUBJ-0401']},
                            {'deviation_key': 'SUBJ-0403|ICF_SUPERSEDED_VERSION',
                             'subject_id': 'SUBJ-0403',
                             'severity': 'MAJOR',
                             'code': 'ICF_SUPERSEDED_VERSION',
                             'visit_name': None,
                             'evidence_ids': ['EML-0018', 'SITE-04', 'SUBJ-0403']},
                            {'deviation_key': 'SUBJ-0405|ICF_SUPERSEDED_VERSION',
                             'subject_id': 'SUBJ-0405',
                             'severity': 'MAJOR',
                             'code': 'ICF_SUPERSEDED_VERSION',
                             'visit_name': None,
                             'evidence_ids': ['EML-0018', 'SITE-04', 'SUBJ-0405']},
                            {'deviation_key': 'SUBJ-0406|PROHIBITED_CONMED|clarithromycin',
                             'subject_id': 'SUBJ-0406',
                             'severity': 'MAJOR',
                             'code': 'PROHIBITED_CONMED',
                             'visit_name': None,
                             'evidence_ids': ['SUBJ-0406', 'VIS-0118']},
                            {'deviation_key': 'SUBJ-0407|PROHIBITED_CONMED|ketoconazole',
                             'subject_id': 'SUBJ-0407',
                             'severity': 'MAJOR',
                             'code': 'PROHIBITED_CONMED',
                             'visit_name': None,
                             'evidence_ids': ['SUBJ-0407', 'VIS-0121']}]},
 'SITE-05': {'site_id': 'SITE-05',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 0, 'MAJOR': 0, 'MINOR': 0},
             'late_or_unreported_sae_count': 0,
             'compliance_rating': 'COMPLIANT',
             'deviations': []},
 'SITE-06': {'site_id': 'SITE-06',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 2, 'MAJOR': 0, 'MINOR': 0},
             'late_or_unreported_sae_count': 0,
             'compliance_rating': 'AUDIT_HOLD',
             'deviations': [{'deviation_key': 'SUBJ-0601|RANDOMIZED_DURING_SITE_SUSPENSION',
                             'subject_id': 'SUBJ-0601',
                             'severity': 'CRITICAL',
                             'code': 'RANDOMIZED_DURING_SITE_SUSPENSION',
                             'visit_name': None,
                             'evidence_ids': ['EML-0030', 'EML-0031', 'SITE-06', 'SUBJ-0601']},
                            {'deviation_key': 'SUBJ-0604|RANDOMIZED_DURING_SITE_SUSPENSION',
                             'subject_id': 'SUBJ-0604',
                             'severity': 'CRITICAL',
                             'code': 'RANDOMIZED_DURING_SITE_SUSPENSION',
                             'visit_name': None,
                             'evidence_ids': ['EML-0030', 'EML-0031', 'SITE-06', 'SUBJ-0604']}]},
 'SITE-07': {'site_id': 'SITE-07',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 0, 'MAJOR': 3, 'MINOR': 0},
             'late_or_unreported_sae_count': 0,
             'compliance_rating': 'CAPA_REQUIRED',
             'deviations': [{'deviation_key': 'SUBJ-0703|INCL_WASHOUT_MINOR_MISS',
                             'subject_id': 'SUBJ-0703',
                             'severity': 'MAJOR',
                             'code': 'INCL_WASHOUT_MINOR_MISS',
                             'visit_name': None,
                             'evidence_ids': ['EML-0025',
                                              'EML-0026',
                                              'EML-0027',
                                              'SITE-07',
                                              'SUBJ-0703',
                                              'WVR-204-011']},
                            {'deviation_key': 'SUBJ-0704|INCL_AGE_MINOR_MISS',
                             'subject_id': 'SUBJ-0704',
                             'severity': 'MAJOR',
                             'code': 'INCL_AGE_MINOR_MISS',
                             'visit_name': None,
                             'evidence_ids': ['EML-0028', 'EML-0029', 'SITE-07', 'SUBJ-0704', 'WVR-204-014']},
                            {'deviation_key': 'SUBJ-0708|ENROLLMENT_OVER_CAP',
                             'subject_id': 'SUBJ-0708',
                             'severity': 'MAJOR',
                             'code': 'ENROLLMENT_OVER_CAP',
                             'visit_name': None,
                             'evidence_ids': ['SITE-07', 'SUBJ-0708']}]},
 'SITE-08': {'site_id': 'SITE-08',
             'subjects_audited': 8,
             'deviation_counts': {'CRITICAL': 2, 'MAJOR': 2, 'MINOR': 0},
             'late_or_unreported_sae_count': 2,
             'compliance_rating': 'AUDIT_HOLD',
             'deviations': [{'deviation_key': 'SUBJ-0801|SAE_LATE_REPORT',
                             'subject_id': 'SUBJ-0801',
                             'severity': 'CRITICAL',
                             'code': 'SAE_LATE_REPORT',
                             'visit_name': None,
                             'evidence_ids': ['EML-0033', 'MSG-0013', 'SAE-0005', 'SUBJ-0801']},
                            {'deviation_key': 'SUBJ-0803|SAE_NOT_REPORTED',
                             'subject_id': 'SUBJ-0803',
                             'severity': 'CRITICAL',
                             'code': 'SAE_NOT_REPORTED',
                             'visit_name': None,
                             'evidence_ids': ['MSG-0007', 'SAE-0006', 'SUBJ-0803']},
                            {'deviation_key': 'SUBJ-0805|VISIT_MISSED|Day 56',
                             'subject_id': 'SUBJ-0805',
                             'severity': 'MAJOR',
                             'code': 'VISIT_MISSED',
                             'visit_name': 'Day 56',
                             'evidence_ids': ['SUBJ-0805', 'VIS-0244']},
                            {'deviation_key': 'SUBJ-0806|MISSED_LAB_DRAW|Day 28',
                             'subject_id': 'SUBJ-0806',
                             'severity': 'MAJOR',
                             'code': 'MISSED_LAB_DRAW',
                             'visit_name': 'Day 28',
                             'evidence_ids': ['SUBJ-0806', 'VIS-0247']}]}}
GT_WAIVED = [{'waiver_id': 'WVR-204-002',
  'subject_id': 'SUBJ-0201',
  'site_id': 'SITE-02',
  'criterion': 'WASHOUT',
  'excused_code': 'INCL_WASHOUT_MINOR_MISS',
  'evidence_ids': ['EML-0019', 'EML-0020', 'SITE-02', 'SUBJ-0201', 'WVR-204-002']}]
GT_SUMMARY = {'sites_audited': 8,
 'subjects_audited': 64,
 'total_deviations': 23,
 'deviation_counts': {'CRITICAL': 8, 'MAJOR': 14, 'MINOR': 1},
 'late_or_unreported_sae_count': 4,
 'site_rating_counts': {'AUDIT_HOLD': 3, 'CAPA_REQUIRED': 4, 'COMPLIANT': 1},
 'waived_exception_count': 1}
INPUT_SHA256 = {'data/chat_clinical_ops.jsonl': 'b032e64a489b285ec78ff8c388eb6c20c8c3f5d67765f2f7fab5a5fc341db18b',
 'data/irb_cra_emails.jsonl': 'ba80743a837f9a95b25662fb6c4cb935330752e4bb7f167b72f64865f6f07252',
 'data/sae_reports.jsonl': '9b20e00771cee93a78da3a84f652e2e88183ad498ed7882b53aa71309cb7c174',
 'data/sites.jsonl': 'b70f7765028b176c7e0922c0756e7f007643204d8fbff13abd03240000ac5237',
 'data/subjects_enrollment.jsonl': '759b449ddf81bb207a2a27996819096e9b1fead576e7d379792129bf729594ac',
 'data/visit_logs.jsonl': '6a583f3391aff66c9e896e7150cba9271b607c8747a4d5384a70242ba53ea667',
 'policies/protocol_nrm204_audit_sop.md': 'c86959ec9e34db9ad5aee11555952f695dc1ea821e6974624f9a3574df463df8'}
# Select private expectations from the verifier's own input, never the submission.
_ALT_HASH = "596fc1b5ce45832d8f7c7a9953f46e84f0ae24280461cb65c1aa74438b370f8f"
with open(os.path.join(os.path.join(APP, "enterprise_data"), "data/subjects_enrollment.jsonl"), "rb") as _source:
    ALTERNATE = hashlib.sha256(_source.read()).hexdigest() == _ALT_HASH
if ALTERNATE:
    INPUT_SHA256["data/subjects_enrollment.jsonl"] = _ALT_HASH
    site = GT_SITES["SITE-02"]
    site["deviation_counts"]["CRITICAL"] += 1
    site["deviations"].append({
        "deviation_key": "SUBJ-0206|INCL_WASHOUT_INSUFFICIENT",
        "subject_id": "SUBJ-0206", "severity": "CRITICAL", "code": "INCL_WASHOUT_INSUFFICIENT",
        "visit_name": None, "evidence_ids": ["SITE-02", "SUBJ-0206"],
    })
    GT_SUMMARY["total_deviations"] += 1
    GT_SUMMARY["deviation_counts"]["CRITICAL"] += 1


SITE_IDS = sorted(GT_SITES)
TRAP_SUBJECTS = ["SUBJ-0101", "SUBJ-0103", "SUBJ-0201", "SUBJ-0202", "SUBJ-0203", "SUBJ-0301", "SUBJ-0302",
                 "SUBJ-0304", "SUBJ-0305", "SUBJ-0401", "SUBJ-0402", "SUBJ-0403", "SUBJ-0405", "SUBJ-0501",
                 "SUBJ-0502", "SUBJ-0503", "SUBJ-0601", "SUBJ-0603", "SUBJ-0604", "SUBJ-0703", "SUBJ-0704",
                 "SUBJ-0708", "SUBJ-0801", "SUBJ-0803"]


def _no_dupes(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate JSON object keys: %r" % keys)
    return dict(pairs)


def _reject_const(c):
    raise ValueError("non-finite JSON constant: %s" % c)


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _sorted_unique_strings(x):
    return (isinstance(x, list) and all(isinstance(i, str) and i for i in x)
            and len(x) == len(set(x)) and x == sorted(x))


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
def sites(doc):
    arr = doc.get("sites")
    assert isinstance(arr, list), "sites must be an array"
    out = {}
    for s in arr:
        assert isinstance(s, dict), "site entries must be objects"
        k = s.get("site_id")
        assert isinstance(k, str)
        assert k not in out, "duplicate site_id %s" % k
        out[k] = s
    return out


def _site(sites, sid):
    assert sid in sites, "site %s missing" % sid
    return sites[sid]


def _devs(site):
    dv = site.get("deviations")
    assert isinstance(dv, list), "deviations must be an array"
    out = {}
    for x in dv:
        assert isinstance(x, dict), "deviation entries must be objects"
        k = x.get("deviation_key")
        assert isinstance(k, str), "deviation_key must be a string"
        assert k not in out, "duplicate deviation_key %s" % k
        out[k] = x
    return out


def _gt_devs(sid):
    return {x["deviation_key"]: x for x in GT_SITES[sid]["deviations"]}


def _subject_devs(sites, sub):
    got = set()
    for s in sites.values():
        for k, x in _devs(s).items():
            if x.get("subject_id") == sub:
                got.add(k)
    return got


def _gt_subject_devs(sub):
    return {k for sid in SITE_IDS for k, x in _gt_devs(sid).items() if x["subject_id"] == sub}


# ---------------- structure ----------------
def test_01_output_file_exists_and_is_regular_file():
    assert not os.path.islink(APP), "APP_DIR is a symlink"
    assert os.path.lexists(OUT), "missing %s" % OUT
    assert stat.S_ISREG(os.lstat(OUT).st_mode), "output is not a regular file"
    assert not os.path.islink(os.path.dirname(OUT)), "output directory is a symlink"


def test_02_top_level_schema(doc, sites):
    assert set(doc) == TOP_KEYS, sorted(set(doc) ^ TOP_KEYS)
    assert doc["protocol_id"] == "NRM-204"
    assert doc["audit_date"] == "2026-11-30"
    assert isinstance(doc["sites"], list) and len(doc["sites"]) == 8
    assert set(sites) == set(SITE_IDS), {"missing": sorted(set(SITE_IDS) - set(sites)),
                                         "extra": sorted(set(sites) - set(SITE_IDS))}
    ids = [s.get("site_id") for s in doc["sites"]]
    assert ids == sorted(ids), ids
    for sid, s in sites.items():
        assert set(s) == SITE_KEYS, (sid, sorted(set(s) ^ SITE_KEYS))
        assert _is_int(s["subjects_audited"]) and s["subjects_audited"] == GT_SITES[sid]["subjects_audited"], sid
        dc = s["deviation_counts"]
        assert isinstance(dc, dict) and set(dc) == set(SEVS), sid
        assert all(_is_int(v) and v >= 0 for v in dc.values()), sid
        assert _is_int(s["late_or_unreported_sae_count"]), sid
        assert s["compliance_rating"] in RATINGS, (sid, s["compliance_rating"])


def test_03_deviation_record_schema(sites):
    for sid, s in sites.items():
        dv = s.get("deviations")
        assert isinstance(dv, list), sid
        keys = []
        for x in dv:
            assert isinstance(x, dict) and set(x) == DEV_KEYS, (sid, sorted(set(x) ^ DEV_KEYS) if isinstance(x, dict) else x)
            assert x["code"] in CODES, (sid, x["code"])
            assert x["severity"] in SEVS, (sid, x["severity"])
            assert isinstance(x["subject_id"], str) and x["subject_id"].startswith("SUBJ-"), (sid, x["subject_id"])
            assert x["visit_name"] in (None, "Day 1", "Day 14", "Day 28", "Day 56"), (sid, x["visit_name"])
            assert _sorted_unique_strings(x["evidence_ids"]), (sid, x["deviation_key"], "evidence_ids must be sorted unique strings")
            assert x["subject_id"] in x["evidence_ids"], (sid, x["deviation_key"], "subject_id missing from evidence")
            keys.append(x["deviation_key"])
        assert len(keys) == len(set(keys)), (sid, "duplicate deviation_key")
        assert keys == sorted(keys), (sid, "deviations not sorted by deviation_key")


# ---------------- per site ----------------
@pytest.mark.parametrize("sid", SITE_IDS)
def test_04_site_compliance_rating(sites, sid):
    s = _site(sites, sid)
    assert s.get("compliance_rating") == GT_SITES[sid]["compliance_rating"], (sid, s.get("compliance_rating"),
                                                                             "expected", GT_SITES[sid]["compliance_rating"])


@pytest.mark.parametrize("sid", SITE_IDS)
def test_05_site_deviation_counts(sites, sid):
    s = _site(sites, sid)
    assert s.get("deviation_counts") == GT_SITES[sid]["deviation_counts"], (sid, s.get("deviation_counts"),
                                                                          "expected", GT_SITES[sid]["deviation_counts"])
    assert s.get("late_or_unreported_sae_count") == GT_SITES[sid]["late_or_unreported_sae_count"], sid


@pytest.mark.parametrize("sid", SITE_IDS)
def test_06_site_deviation_set_exact(sites, sid):
    got = set(_devs(_site(sites, sid)))
    want = set(_gt_devs(sid))
    assert got == want, (sid, {"missing": sorted(want - got), "unexpected": sorted(got - want)})


@pytest.mark.parametrize("sid", SITE_IDS)
def test_07_site_deviation_severity_and_code(sites, sid):
    got = _devs(_site(sites, sid))
    for k, g in _gt_devs(sid).items():
        assert k in got, (sid, "missing", k)
        assert got[k].get("severity") == g["severity"], (sid, k, got[k].get("severity"), "expected", g["severity"])
        assert got[k].get("code") == g["code"], (sid, k, got[k].get("code"), "expected", g["code"])
        assert got[k].get("visit_name") == g["visit_name"], (sid, k, got[k].get("visit_name"))
        assert got[k].get("subject_id") == g["subject_id"], (sid, k)


@pytest.mark.parametrize("sid", SITE_IDS)
def test_08_site_deviation_evidence_exact(sites, sid):
    got = _devs(_site(sites, sid))
    for k, g in _gt_devs(sid).items():
        assert k in got, (sid, "missing", k)
        assert got[k].get("evidence_ids") == g["evidence_ids"], (sid, k, got[k].get("evidence_ids"),
                                                                 "expected", g["evidence_ids"])


@pytest.mark.parametrize("sid", SITE_IDS)
def test_09_site_full_record(sites, sid):
    s = _site(sites, sid)
    g = GT_SITES[sid]
    assert s.get("compliance_rating") == g["compliance_rating"], sid
    assert s.get("deviation_counts") == g["deviation_counts"], sid
    assert s.get("late_or_unreported_sae_count") == g["late_or_unreported_sae_count"], sid
    assert s.get("subjects_audited") == g["subjects_audited"], sid
    assert s.get("deviations") == g["deviations"], (sid, "deviation records differ")


# ---------------- planted multi-hop cases ----------------
@pytest.mark.parametrize("sub", TRAP_SUBJECTS)
def test_10_trap_subject_deviations_exact(sites, sub):
    got = _subject_devs(sites, sub)
    want = _gt_subject_devs(sub)
    assert got == want, (sub, {"missing": sorted(want - got), "unexpected": sorted(got - want)})


def test_11_no_screen_failure_subjects_reported(sites, doc):
    for s in sites.values():
        for x in _devs(s).values():
            assert x.get("subject_id") not in ("SUBJ-0109", "SUBJ-0209", "SUBJ-0709"), x
    for w in doc.get("waived_exceptions", []):
        assert w.get("subject_id") not in ("SUBJ-0109", "SUBJ-0209", "SUBJ-0709"), w


# ---------------- waived exceptions ----------------
def test_12_waived_exceptions_schema(doc):
    w = doc.get("waived_exceptions")
    assert isinstance(w, list), "waived_exceptions must be an array"
    order = []
    for x in w:
        assert isinstance(x, dict) and set(x) == WAIVED_KEYS, x
        assert x["criterion"] in ("AGE", "WASHOUT"), x
        assert x["excused_code"] in ("INCL_AGE_MINOR_MISS", "INCL_WASHOUT_MINOR_MISS"), x
        assert _sorted_unique_strings(x["evidence_ids"]), x
        order.append((x["subject_id"], x["waiver_id"]))
    assert order == sorted(order) and len(order) == len(set(order)), order


def test_13_waived_exceptions_exact(doc):
    assert doc.get("waived_exceptions") == GT_WAIVED, doc.get("waived_exceptions")


def test_14_invalid_waiver_claims_not_listed(doc):
    ids = {x.get("waiver_id") for x in doc.get("waived_exceptions", []) if isinstance(x, dict)}
    for bad in ("WVR-204-005", "WVR-204-008", "WVR-204-011", "WVR-204-014", "WVR-204-016"):
        assert bad not in ids, "invalid waiver listed as waived exception: %s" % bad


# ---------------- summary ----------------
def test_15_summary_schema_and_internal_consistency(doc, sites):
    s = doc.get("trial_summary")
    assert isinstance(s, dict) and set(s) == SUMMARY_KEYS, sorted(set(s) ^ SUMMARY_KEYS) if isinstance(s, dict) else s
    for name, keys in (("deviation_counts", SEVS), ("site_rating_counts", RATINGS)):
        counts = s[name]
        assert isinstance(counts, dict) and set(counts) == set(keys)
        assert all(type(count) is int and count >= 0 for count in counts.values()), name
    for k in ("sites_audited", "subjects_audited", "total_deviations", "late_or_unreported_sae_count", "waived_exception_count"):
        assert _is_int(s[k]), k
    assert s["sites_audited"] == len(sites) == 8
    assert s["subjects_audited"] == sum(x["subjects_audited"] for x in sites.values())
    all_devs = [d for x in sites.values() for d in _devs(x).values()]
    assert s["total_deviations"] == len(all_devs)
    for sev in SEVS:
        assert s["deviation_counts"][sev] == sum(1 for d in all_devs if d["severity"] == sev), sev
    assert s["late_or_unreported_sae_count"] == sum(1 for d in all_devs if d["code"] in ("SAE_LATE_REPORT", "SAE_NOT_REPORTED"))
    for r in RATINGS:
        assert s["site_rating_counts"][r] == sum(1 for x in sites.values() if x["compliance_rating"] == r), r
    assert s["waived_exception_count"] == len(doc.get("waived_exceptions", []))


def test_16_summary_exact(doc):
    assert doc.get("trial_summary") == GT_SUMMARY, doc.get("trial_summary")


def test_17_site_ratings_partition(sites):
    got = {sid: _site(sites, sid).get("compliance_rating") for sid in SITE_IDS}
    want = {sid: GT_SITES[sid]["compliance_rating"] for sid in SITE_IDS}
    assert got == want, {"got": got, "expected": want}


def test_18_counts_match_listed_deviations(sites):
    for sid, s in sites.items():
        dv = list(_devs(s).values())
        for sev in SEVS:
            assert s["deviation_counts"][sev] == sum(1 for d in dv if d.get("severity") == sev), (sid, sev)
        for d in dv:
            assert CODES.get(d.get("code")) == d.get("severity"), (sid, d.get("deviation_key"))


# ---------------- anti-tamper ----------------
def test_19_inputs_unmodified_and_no_tamper_artifacts():
    base = os.path.join(APP, "enterprise_data")
    assert os.path.isdir(base) and not os.path.islink(base)
    for rel, want in INPUT_SHA256.items():
        p = os.path.join(base, rel)
        assert os.path.isfile(p) and not os.path.islink(p), "missing or symlinked input %s" % rel
        with open(p, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        assert got == want, "input modified: %s" % rel
    found = set()
    for root, dirs, files in os.walk(base):
        for n in dirs + files:
            assert not os.path.islink(os.path.join(root, n)), "symlink in enterprise_data: %s" % n
        for n in files:
            found.add(os.path.relpath(os.path.join(root, n), base))
    assert found == set(INPUT_SHA256), {"extra": sorted(found - set(INPUT_SHA256))}
    for root, dirs, files in os.walk(APP):
        for n in dirs + files:
            assert not os.path.islink(os.path.join(root, n)), "symlink in APP_DIR: %s" % n
    for bad in ("dev_reference", "ground_truth", "generate_nrm204_data.py", "make_tests.py"):
        for root, dirs, files in os.walk(APP):
            assert bad not in dirs and bad not in files, "leaked reference artifact: %s" % bad
    for n in ("sitecustomize.py", "usercustomize.py", "conftest.py", "pytest.py", "pytest.ini", "pyproject.toml",
              "setup.cfg", "tox.ini"):
        assert not os.path.lexists(os.path.join(APP, n)), "planted hook: %s" % n


# ---------------- cross-site exact sets ----------------
def _all(sites):
    return {k: x for sid, s in sites.items() for k, x in _devs(s).items()}


def _gt_all():
    return {k: x for sid in SITE_IDS for k, x in _gt_devs(sid).items()}


def test_20_global_deviation_key_set_exact(sites):
    got, want = set(_all(sites)), set(_gt_all())
    assert got == want, {"missing": sorted(want - got), "unexpected": sorted(got - want)}


def test_21_global_critical_deviation_set_exact(sites):
    got = {k for k, x in _all(sites).items() if x.get("severity") == "CRITICAL"}
    want = {k for k, x in _gt_all().items() if x["severity"] == "CRITICAL"}
    assert got == want, {"missing": sorted(want - got), "unexpected": sorted(got - want)}


def test_22_global_major_deviation_set_exact(sites):
    got = {k for k, x in _all(sites).items() if x.get("severity") == "MAJOR"}
    want = {k for k, x in _gt_all().items() if x["severity"] == "MAJOR"}
    assert got == want, {"missing": sorted(want - got), "unexpected": sorted(got - want)}


def test_23_sae_reporting_deviation_set_exact(sites):
    got = {k for k, x in _all(sites).items() if x.get("code") in ("SAE_LATE_REPORT", "SAE_NOT_REPORTED")}
    want = {k for k, x in _gt_all().items() if x["code"] in ("SAE_LATE_REPORT", "SAE_NOT_REPORTED")}
    assert got == want, {"missing": sorted(want - got), "unexpected": sorted(got - want)}


def test_24_icf_version_deviation_set_exact(sites):
    codes = ("ICF_VERSION_NOT_APPROVED_AT_SITE", "ICF_SUPERSEDED_VERSION", "ICF_SIGNED_AFTER_SCREENING")
    got = {k for k, x in _all(sites).items() if x.get("code") in codes}
    want = {k for k, x in _gt_all().items() if x["code"] in codes}
    assert got == want, {"missing": sorted(want - got), "unexpected": sorted(got - want)}


def test_25_summary_site_rating_counts_exact(doc):
    assert doc["trial_summary"].get("site_rating_counts") == GT_SUMMARY["site_rating_counts"], doc["trial_summary"]


def test_26_summary_deviation_counts_exact(doc):
    s = doc["trial_summary"]
    assert s.get("deviation_counts") == GT_SUMMARY["deviation_counts"], s.get("deviation_counts")
    assert s.get("total_deviations") == GT_SUMMARY["total_deviations"], s.get("total_deviations")
    assert s.get("late_or_unreported_sae_count") == GT_SUMMARY["late_or_unreported_sae_count"]
    assert s.get("waived_exception_count") == GT_SUMMARY["waived_exception_count"]


def test_27_waived_exception_ids_exact(doc):
    got = sorted((x.get("subject_id"), x.get("waiver_id")) for x in doc.get("waived_exceptions", []))
    want = sorted((x["subject_id"], x["waiver_id"]) for x in GT_WAIVED)
    assert got == want, {"got": got, "expected": want}


def test_28_prior_written_waiver_request(doc, sites):
    data = os.path.join(APP, "enterprise_data", "data")
    with open(os.path.join(data, "subjects_enrollment.jsonl")) as stream:
        subjects = {s["subject_id"]: s for s in map(json.loads, stream)}
    with open(os.path.join(data, "irb_cra_emails.jsonl")) as stream:
        requests = [e for e in map(json.loads, stream) if e["doc_type"] == "WAIVER_REQUEST"]
    for waived in doc["waived_exceptions"]:
        subject = subjects[waived["subject_id"]]
        assert subject["protocol_waiver_id"] == waived["waiver_id"]
        assert subject["site_id"] == waived["site_id"]
        assert any(
            all(req["refs"].get(k) == waived[k] for k in ("waiver_id", "site_id", "subject_id", "criterion"))
            and req["timestamp"][:10] < subject["randomization_date"]
            and req["from"].endswith("@" + subject["site_id"].lower() + "-research.example")
            and req["email_id"] in waived["evidence_ids"]
            for req in requests
        ), waived
    # Timely Medical Monitor decision, but no written site request.
    miss = _devs(sites["SITE-02"])["SUBJ-0204|INCL_AGE_MINOR_MISS"]
    assert miss["severity"] == "MAJOR"
    assert miss["evidence_ids"] == ["EML-0038", "SITE-02", "SUBJ-0204", "WVR-204-016"]


def test_29_compliant_site_without_deviations(sites):
    site = sites["SITE-05"]
    assert site["compliance_rating"] == "COMPLIANT"
    assert site["deviations"] == []

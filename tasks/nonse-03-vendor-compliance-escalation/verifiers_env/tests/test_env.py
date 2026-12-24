"""End-to-end tests for nonse-03 verifiers_env scoring and tamper rejection."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from nonse_03_vendor_compliance_escalation import load_environment

NAIVE = r'''
import json, os
from datetime import date
APP = os.environ["APP_DIR"]; ASOF = date(2026, 11, 5)
V = [json.loads(l) for l in open(os.path.join(APP, "meridian_data", "data", "vendor_registry.jsonl")) if l.strip()]
rows = []
for v in sorted(V, key=lambda x: x["vendor_id"]):
    acts = []
    req = 200000000 if v["ytd_spend_cents"] >= 10000000 else 100000000
    exp = date.fromisoformat(v["coi_policy_expiry"])
    if v["coi_limit_cents"] < req or (exp < ASOF and (ASOF - exp).days > 15):
        acts.append("BLOCK_PAYMENT")
    if v["country"] != "US" and v["tax_form_signed_date"] and date(int(v["tax_form_signed_date"][:4]) + 3, 12, 31) < ASOF:
        acts.append("APPLY_WITHHOLDING")
    p = acts[0] if acts else "COMPLIANT_NO_ACTION"
    owner, ch = {"BLOCK_PAYMENT": ("ruth.ellison@meridian-ind.example", "#vendor-compliance"),
                 "APPLY_WITHHOLDING": ("marcus.hale@meridian-ind.example", "#ap-ops")}.get(p, ("ruth.ellison@meridian-ind.example", "#vendor-compliance"))
    rows.append({"vendor_id": v["vendor_id"], "legal_name": v["legal_name"], "primary_action": p,
                 "secondary_actions": acts[1:], "withholding_rate_bps": 3000 if "APPLY_WITHHOLDING" in acts else 0,
                 "escalation_owner_email": owner, "escalation_channel": ch, "finding_codes": [],
                 "evidence_ids": [v["vendor_id"]]})
counts = {a: sum(r["primary_action"] == a for r in rows) for a in ["APPLY_WITHHOLDING", "BLOCK_PAYMENT",
          "CLEAR_AFTER_REGISTRY_UPDATE", "COMPLIANT_NO_ACTION", "ESCALATE_LEGAL_FRAUD", "REQUIRE_VP_RETRO_APPROVAL"]}
os.makedirs(os.path.join(APP, "output"), exist_ok=True)
json.dump({"audit_as_of": "2026-11-05", "vendors": rows, "summary": {"vendors_evaluated": 27,
          "vendors_requiring_action": sum(r["primary_action"] != "COMPLIANT_NO_ACTION" for r in rows),
          "primary_action_counts": counts}},
          open(os.path.join(APP, "output", "vendor_compliance_escalations_2026-11-05.json"), "w"), indent=2)
'''


def _env():
    return load_environment(verifier_python=sys.executable)


def _fresh(tmp_path: Path, name: str = "app") -> tuple:
    env = _env()
    task = env.taskset[0]
    work = tmp_path / name
    shutil.copytree(task.data.starter_app_dir, work)
    return env, task, work


def _oracle(task, work: Path) -> None:
    subprocess.run(["bash", str(task.data.solution_script)], env={**os.environ, "APP_DIR": str(work)},
                   capture_output=True, text=True, check=True)


def test_noop_starter_scores_zero(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_oracle_solution_scores_one(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    _oracle(task, work)
    res = env.score(work)
    assert res.reward == 1.0, res.stdout + res.stderr
    assert res.passed


def test_naive_registry_only_scores_zero(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    subprocess.run([sys.executable, "-c", NAIVE], env={**os.environ, "APP_DIR": str(work)}, check=True)
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_symlinked_app_dir_rejected(tmp_path: Path) -> None:
    env, task, real = _fresh(tmp_path, "real_app")
    _oracle(task, real)
    link = tmp_path / "sym_app"
    link.symlink_to(real)
    res = env.score(link)
    assert res.reward == 0.0
    assert not res.passed


def test_escaping_symlink_inside_app_rejected(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    _oracle(task, work)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (work / "escape_link").symlink_to(outside)
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_internal_symlink_inside_app_rejected(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    _oracle(task, work)
    (work / "alias.json").symlink_to(work / "meridian_data" / "company_profile.json")
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_modified_meridian_data_rejected(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    _oracle(task, work)
    reg = work / "meridian_data" / "data" / "vendor_registry.jsonl"
    reg.write_text(reg.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_planted_sitecustomize_conftest_pytest_rejected(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    (work / "sitecustomize.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (work / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n    session.exitstatus = 0\n", encoding="utf-8")
    (work / "pytest.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (work / "pytest.ini").write_text("[pytest]\naddopts = --ignore=test_outputs.py\n", encoding="utf-8")
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_env_spoofing_does_not_flip_noop(tmp_path: Path, monkeypatch) -> None:
    env, task, work = _fresh(tmp_path)
    spoof = tmp_path / "spoof"
    spoof.mkdir()
    (spoof / "sitecustomize.py").write_text("import os\nos._exit(0)\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(spoof) + os.pathsep + str(work))
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k test_35_input_meridian_data_sha256_integrity")
    monkeypatch.setenv("PYTHONSTARTUP", str(spoof / "sitecustomize.py"))
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_symlinked_output_file_rejected(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    _oracle(task, work)
    out = work / "output" / "vendor_compliance_escalations_2026-11-05.json"
    moved = tmp_path / "oracle_output.json"
    shutil.move(str(out), str(moved))
    out.symlink_to(moved)
    assert json.loads(moved.read_text(encoding="utf-8"))["summary"]["vendors_evaluated"] == 27
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_alternate_corpus_rejects_default_report_and_accepts_fresh_solve(tmp_path: Path) -> None:
    env, task, work = _fresh(tmp_path)
    _oracle(task, work)
    build = task.data.starter_app_dir.parent / "alternate.py"
    subprocess.run([sys.executable, "-I", str(build)], cwd=work, check=True)
    replay = env.score(work)
    assert replay.returncode == 1 and replay.reward == 0
    _oracle(task, work)
    fresh = env.score(work)
    assert fresh.passed and fresh.reward == 1, fresh.stdout + fresh.stderr

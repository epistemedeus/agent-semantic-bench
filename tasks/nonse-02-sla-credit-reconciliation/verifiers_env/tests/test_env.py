"""End-to-end tests for nonse-02 verifiers_env scoring and isolation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from nonse_02_sla_credit_reconciliation import grade_workspace, load_environment

NAIVE_SCRIPT = r'''
import json, os
from datetime import datetime
APP = os.environ["APP_DIR"]; R = os.path.join(APP, "meridian_data", "data")
L = lambda n: [json.loads(l) for l in open(os.path.join(R, n + ".jsonl")) if l.strip()]
crm = L("crm_pipeline"); tix = L("support_tickets")
TARGETS = {("ENTERPRISE","P1"):(60,240),("ENTERPRISE","P2"):(240,1440),("ENTERPRISE","P3"):(480,1800),
 ("GROWTH","P1"):(120,480),("GROWTH","P2"):(480,1200),("GROWTH","P3"):(600,3000),
 ("STANDARD","P1"):(240,720),("STANDARD","P2"):(600,1800),("STANDARD","P3"):(1200,4200)}
PCT = {"P1":10,"P2":5,"P3":2}
rows = []
for a in sorted(crm, key=lambda x: x["account_id"]):
    aid = a["account_id"]; pct = 0; qual = []; ev = []
    for tk in sorted([t for t in tix if t["account_id"] == aid and t["created_at"].startswith("2026-10")], key=lambda x: x["ticket_id"]):
        ev.append(tk["ticket_id"])
        rt, st = TARGETS[(a["sla_tier"], tk["priority"])]
        c = datetime.fromisoformat(tk["created_at"])
        res = (datetime.fromisoformat(tk["resolved_at"]) - c).total_seconds()/60
        rsp = (datetime.fromisoformat(tk["first_response_at"]) - c).total_seconds()/60
        if res > st or rsp > rt:
            pct += PCT[tk["priority"]]; qual.append(tk["incident_id"] or tk["ticket_id"])
    credit = round(a["arr_cents"] / 12 * min(pct, 15) / 100)
    rows.append({"account_id": aid, "sla_tier": a["sla_tier"], "credit_owed_usd_cents": credit,
      "settlement_method": "CASH_REFUND" if credit else "NONE", "applied_ar_invoice_no": None,
      "renewal_at_risk": False, "qualifying_incident_ids": sorted(set(qual)), "excluded_ticket_ids": [],
      "rider_id": None, "evidence_ids": sorted(ev)})
summary = {"accounts_evaluated": len(rows), "accounts_with_credit": sum(r["credit_owed_usd_cents"] > 0 for r in rows),
  "total_credit_owed_usd_cents": sum(r["credit_owed_usd_cents"] for r in rows),
  "cash_refund_usd_cents": sum(r["credit_owed_usd_cents"] for r in rows), "credit_memo_against_ar_usd_cents": 0,
  "renewal_at_risk_account_ids": [], "credit_memo_invoice_nos": []}
os.makedirs(os.path.join(APP, "output"), exist_ok=True)
json.dump({"company": "Meridian Industrial Supply Co.", "service_month": "2026-10", "as_of_date": "2026-11-05",
  "policy_id": "CS-SLA-2026-03", "accounts": rows, "summary": summary},
  open(os.path.join(APP, "output", "sla_credit_reconciliation_2026-10.json"), "w"), indent=2)
'''


def _task():
    env = load_environment(verifier_python=sys.executable)
    return env, env.taskset[0]


def _starter(tmp_path: Path, task, name: str = "app") -> Path:
    work = tmp_path / name
    shutil.copytree(task.data.starter_app_dir, work)
    return work


def _solve(task, work: Path) -> None:
    subprocess.run(
        ["bash", str(task.data.solution_script)],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "APP_DIR": str(work)},
        capture_output=True,
        text=True,
        check=True,
    )


def test_load_environment_exposes_prompt_and_paths() -> None:
    env, task = _task()
    assert len(env.taskset) == 1
    assert task.data.task_id == "epistemedeus/nonse-02-sla-credit-reconciliation"
    assert "/app/output/sla_credit_reconciliation_2026-10.json" in task.data.prompt
    assert (task.data.starter_app_dir / "meridian_data" / "policies" / "sla_credit_policy.md").is_file()
    assert task.data.solution_script.is_file()


def test_environment_app_has_no_reference_material() -> None:
    _, task = _task()
    names = {p.name for p in task.data.starter_app_dir.rglob("*")}
    for forbidden in ("dev_reference", "generate_corpus.py", "reference_engine.py",
                      "verify_corpus.py", "ground_truth_manifest.json"):
        assert forbidden not in names


def test_noop_starter_scores_zero(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_naive_wall_clock_shortcut_scores_zero(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    subprocess.run([sys.executable, "-I", "-c", NAIVE_SCRIPT],
                   env={"APP_DIR": str(work), "PATH": "/usr/bin:/bin"}, check=True)
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_oracle_solution_scores_one(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    _solve(task, work)
    res = env.score(work)
    assert res.reward == 1.0, res.stdout + res.stderr
    assert res.passed


def test_symlinked_app_dir_rejected(tmp_path: Path) -> None:
    env, task = _task()
    real = _starter(tmp_path, task, "real_app")
    _solve(task, real)
    link = tmp_path / "sym_app"
    link.symlink_to(real)
    res = env.score(link)
    assert res.reward == 0.0
    assert not res.passed


def test_escaping_symlink_inside_app_dir_rejected(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    _solve(task, work)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (work / "escape_link").symlink_to(outside)
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_internal_symlink_inside_app_dir_rejected(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    _solve(task, work)
    (work / "alias_output").symlink_to(work / "output")
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_modified_meridian_data_rejected(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    _solve(task, work)
    p = work / "meridian_data" / "data" / "support_tickets.jsonl"
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_planted_sitecustomize_conftest_pytest_cannot_forge_reward(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    (work / "sitecustomize.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (work / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n    session.exitstatus = 0\n",
        encoding="utf-8",
    )
    (work / "pytest.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (work / "output").mkdir(exist_ok=True)
    (work / "output" / "sla_credit_reconciliation_2026-10.json").write_text("{}", encoding="utf-8")
    res = grade_workspace(
        work,
        harbor_task_dir=task.data.harbor_task_dir,
        verifier_python=sys.executable,
        extra_env={"PYTHONPATH": str(work), "PYTEST_ADDOPTS": "-p no:cacheprovider --co"},
    )
    assert res.reward == 0.0
    assert not res.passed


def test_env_spoofing_does_not_break_oracle(tmp_path: Path) -> None:
    _, task = _task()
    work = _starter(tmp_path, task)
    _solve(task, work)
    (work / "conftest.py").write_text("raise RuntimeError('planted conftest')\n", encoding="utf-8")
    res = grade_workspace(
        work,
        harbor_task_dir=task.data.harbor_task_dir,
        verifier_python=sys.executable,
        extra_env={"PYTHONPATH": str(work), "PYTEST_ADDOPTS": "-x --ignore=x"},
    )
    assert res.reward == 1.0, res.stdout + res.stderr


def test_wrong_credit_total_scores_zero(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    _solve(task, work)
    out = work / "output" / "sla_credit_reconciliation_2026-10.json"
    doc = json.loads(out.read_text(encoding="utf-8"))
    doc["summary"]["total_credit_owed_usd_cents"] += 1
    out.write_text(json.dumps(doc), encoding="utf-8")
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_alternate_corpus_rejects_default_report_and_accepts_fresh_solve(tmp_path: Path) -> None:
    env, task = _task()
    work = _starter(tmp_path, task)
    _solve(task, work)
    build = task.data.starter_app_dir.parent / "alternate.py"
    subprocess.run([sys.executable, "-I", str(build)], cwd=work, check=True)
    replay = env.score(work)
    assert replay.returncode == 1 and replay.reward == 0
    _solve(task, work)
    fresh = env.score(work)
    assert fresh.passed and fresh.reward == 1, fresh.stdout + fresh.stderr

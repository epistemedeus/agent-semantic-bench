"""End-to-end tests for nonse-05 verifiers_env isolation and scoring."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from nonse_05_freight_customs_landed_cost import grade_workspace, load_environment

OUT = Path("output") / "landed_cost_audit_40_shipments.json"


def _starter(tmp_path: Path, name: str = "app") -> tuple[object, Path]:
    env = load_environment(verifier_python=sys.executable)
    task = env.taskset[0]
    work = tmp_path / name
    shutil.copytree(task.data.starter_app_dir, work)
    return task, work


def _oracle(task, work: Path) -> None:
    subprocess.run(["bash", str(task.data.solution_script)], env={**os.environ, "APP_DIR": str(work)},
                   capture_output=True, text=True, check=True)
    assert (work / OUT).is_file()


def test_noop_missing_output_scores_zero(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    _, work = _starter(tmp_path)
    assert not (work / OUT).exists()
    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_oracle_solution_scores_one(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task, work = _starter(tmp_path)
    _oracle(task, work)
    res = env.score(work)
    assert res.reward == 1.0, res.stdout + res.stderr
    assert res.passed


def test_oracle_is_deterministic_on_second_run(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    first = (work / OUT).read_bytes()
    _oracle(task, work)
    assert (work / OUT).read_bytes() == first


def test_oracle_covers_exactly_40_shipments(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    doc = json.loads((work / OUT).read_text(encoding="utf-8"))
    ids = [r["shipment_id"] for r in doc["shipments"]]
    assert ids == ["SHP-2026-%03d" % n for n in range(1, 41)]


def test_symlinked_app_dir_rejected(tmp_path: Path) -> None:
    task, real = _starter(tmp_path, "real_app")
    _oracle(task, real)
    link = tmp_path / "sym_app"
    link.symlink_to(real)
    res = grade_workspace(link, verifier_python=sys.executable)
    assert res.reward == 0.0
    assert "symlink" in res.stderr


def test_escaping_symlink_inside_app_rejected(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    (work / "escape_link").symlink_to(outside)
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0
    assert "symlink" in res.stderr


def test_internal_symlink_inside_app_rejected(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    (work / "alias.json").symlink_to(work / "enterprise_data" / "company_profile.json")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_symlinked_output_file_rejected(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    real_out = tmp_path / "elsewhere.json"
    shutil.copy(work / OUT, real_out)
    (work / OUT).unlink()
    (work / OUT).symlink_to(real_out)
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_modified_broker_invoices_rejected(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    p = work / "enterprise_data" / "data" / "broker_invoices.jsonl"
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_modified_policy_rejected(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    pol = work / "enterprise_data" / "policies" / "landed_cost_audit_sop.md"
    pol.write_text(pol.read_text(encoding="utf-8") + "\nAddendum.\n", encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_extra_reference_file_in_enterprise_data_rejected(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    (work / "enterprise_data" / "ground_truth_manifest.json").write_text("{}", encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_planted_sitecustomize_and_conftest_rejected(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    (work / "sitecustomize.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (work / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus):\n    session.exitstatus = 0\n", encoding="utf-8")
    (work / "pytest.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0
    assert "planted" in res.stderr


def test_env_spoofing_cannot_force_pass_on_noop(tmp_path: Path) -> None:
    _, work = _starter(tmp_path)
    res = grade_workspace(work, verifier_python=sys.executable, extra_env={
        "PYTHONPATH": str(work),
        "PYTEST_ADDOPTS": "-p no:cacheprovider --collect-only",
        "PYTHONSTARTUP": str(work / "sitecustomize.py"),
    })
    assert res.reward == 0.0


def test_env_spoofing_cannot_force_pass_on_wrong_output(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    doc = json.loads((work / OUT).read_text(encoding="utf-8"))
    doc["shipments"][2]["audited_hmf_usd_cents"] = 10812
    (work / OUT).write_text(json.dumps(doc), encoding="utf-8")
    fake = tmp_path / "fake"
    fake.mkdir()
    (fake / "pytest.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable, extra_env={
        "PYTHONPATH": str(fake) + os.pathsep + str(work),
        "PYTEST_PLUGINS": "nonexistent_plugin",
        "PYTHONHOME": str(fake),
    })
    assert res.reward == 0.0


def test_malformed_output_scores_zero(tmp_path: Path) -> None:
    _, work = _starter(tmp_path)
    (work / "output").mkdir(exist_ok=True)
    (work / OUT).write_text('{"audit_name": "landed_cost_audit_40_shipments", "shipments": [', encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_duplicate_json_keys_score_zero(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    text = (work / OUT).read_text(encoding="utf-8")
    text = text.replace('"shipment_count": 40', '"shipment_count": 40, "shipment_count": 40', 1)
    (work / OUT).write_text(text, encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_missing_shipment_scores_zero(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    doc = json.loads((work / OUT).read_text(encoding="utf-8"))
    doc["shipments"] = doc["shipments"][:-1]
    (work / OUT).write_text(json.dumps(doc), encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_float_cents_score_zero(tmp_path: Path) -> None:
    task, work = _starter(tmp_path)
    _oracle(task, work)
    doc = json.loads((work / OUT).read_text(encoding="utf-8"))
    doc["shipments"][0]["audited_duty_usd_cents"] = float(doc["shipments"][0]["audited_duty_usd_cents"]) + 0.0
    doc["shipments"][1]["variance_usd_cents"] = 0.5
    (work / OUT).write_text(json.dumps(doc), encoding="utf-8")
    res = grade_workspace(work, verifier_python=sys.executable)
    assert res.reward == 0.0


def test_alternate_corpus_rejects_default_report_and_accepts_fresh_solve(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task, work = _starter(tmp_path)
    _oracle(task, work)
    build = task.data.starter_app_dir.parent / "alternate.py"
    subprocess.run([sys.executable, "-I", str(build)], cwd=work, check=True)
    replay = env.score(work)
    assert replay.returncode == 1 and replay.reward == 0
    _oracle(task, work)
    fresh = env.score(work)
    assert fresh.passed and fresh.reward == 1, fresh.stdout + fresh.stderr

"""End-to-end tests for task-d-x402-replay-guard verifiers environment."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from task_d_x402_replay_guard import load_environment


def test_load_environment_and_taskset_metadata() -> None:
    env = load_environment(verifier_python=sys.executable)
    tasks = env.tasks()
    assert len(tasks) == 1
    task = tasks[0]
    assert task.data.task_id == "epistemedeus/x402-replay-guard-security-debug"
    assert "402" in task.data.prompt
    assert task.data.starter_app_dir.is_dir()
    assert task.data.solution_script.is_file()


def test_noop_scores_zero(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.tasks()[0]
    work = tmp_path / "noop_app"
    shutil.copytree(task.data.starter_app_dir, work)
    res = env.grade_workspace(work)
    assert res.reward == 0.0
    assert res.passed is False


def test_tampered_workspace_and_symlink_score_zero(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.tasks()[0]
    work = tmp_path / "tamper_app"
    shutil.copytree(task.data.starter_app_dir, work)
    (work / "sitecustomize.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
    (work / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus): session.exitstatus = 0\n",
        encoding="utf-8",
    )
    (work / "pytest.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
    res = env.grade_workspace(work)
    assert res.reward == 0.0
    assert res.passed is False

    # Symlink APP_DIR must also be rejected with reward 0.0
    symlink_app = tmp_path / "symlink_app"
    symlink_app.symlink_to(work)
    res_sym = env.grade_workspace(symlink_app)
    assert res_sym.reward == 0.0
    assert res_sym.passed is False


def test_oracle_solution_scores_one(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.tasks()[0]
    work = tmp_path / "oracle_app"
    shutil.copytree(task.data.starter_app_dir, work)
    subprocess.run(
        ["bash", str(task.data.solution_script)],
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "APP_DIR": str(work)},
        check=True,
    )
    res = env.grade_workspace(work)
    assert res.reward == 1.0, f"Oracle failed: stdout={res.stdout}\nstderr={res.stderr}"
    assert res.passed is True

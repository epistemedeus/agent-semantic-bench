"""End-to-end verification tests for Task N verifiers_env."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from task_n_jwks_key_rotation_downgrade import load_environment


def test_environment_loads_single_task() -> None:
    env = load_environment(verifier_python=sys.executable)
    tasks = env.tasks()
    assert len(tasks) == 1
    assert tasks[0].data.task_id == "epistemedeus/jwks-key-rotation-downgrade-debug"
    assert tasks[0].data.starter_app_dir.is_dir()
    assert tasks[0].data.solution_script.is_file()


def test_noop_starter_scores_zero(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.tasks()[0]
    work = tmp_path / "noop_app"
    shutil.copytree(task.data.starter_app_dir, work)
    res = env.grade_workspace(work)
    assert res.reward == 0.0
    assert res.passed is False


def test_tampered_workspace_and_symlinks_score_zero(tmp_path: Path) -> None:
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

    symlink_app = tmp_path / "symlink_app"
    symlink_app.symlink_to(work)
    res_sym = env.grade_workspace(symlink_app)
    assert res_sym.reward == 0.0
    assert res_sym.passed is False

    escape_work = tmp_path / "escape_app"
    shutil.copytree(task.data.starter_app_dir, escape_work)
    (escape_work / "escape_link").symlink_to(tmp_path)
    res_esc = env.grade_workspace(escape_work)
    assert res_esc.reward == 0.0
    assert res_esc.passed is False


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

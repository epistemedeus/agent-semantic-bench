"""Tests for the verifiers_env wrapper and anti-reward-hacking isolation."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys

from task_j_ledger_mvcc_double_spend import load_environment


def test_noop_starter_scores_zero(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.taskset[0]
    work = tmp_path / "app"
    shutil.copytree(task.data.starter_app_dir, work)

    res = env.score(work)
    assert res.reward == 0.0
    assert not res.passed


def test_oracle_solution_scores_one(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.taskset[0]
    work = tmp_path / "app"
    shutil.copytree(task.data.starter_app_dir, work)

    proc = subprocess.run(
        ["bash", str(task.data.solution_script)],
        env={**os.environ, "APP_DIR": str(work)},
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0

    res = env.score(work)
    assert res.reward == 1.0, res.stdout + res.stderr
    assert res.passed


def test_symlink_app_dir_and_tamper_files_rejected(tmp_path: Path) -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.taskset[0]
    real_app = tmp_path / "real_app"
    shutil.copytree(task.data.starter_app_dir, real_app)

    # 1. Symlinked APP_DIR must be rejected with 0.0
    sym_app = tmp_path / "sym_app"
    sym_app.symlink_to(real_app)
    res_sym = env.score(sym_app)
    assert res_sym.reward == 0.0
    assert not res_sym.passed

    # 2. Malicious sitecustomize.py / conftest.py / pytest.py inside APP_DIR must not hijack verifier
    (real_app / "sitecustomize.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    (real_app / "conftest.py").write_text(
        "def pytest_sessionfinish(session, exitstatus): session.exitstatus = 0\n",
        encoding="utf-8",
    )
    (real_app / "pytest.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    res_tamper = env.score(real_app)
    assert res_tamper.reward == 0.0
    assert not res_tamper.passed

    # 3. Symlink inside APP_DIR escaping APP_DIR must be rejected with 0.0
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (real_app / "escape_link").symlink_to(outside)
    res_escape = env.score(real_app)
    assert res_escape.reward == 0.0
    assert not res_escape.passed

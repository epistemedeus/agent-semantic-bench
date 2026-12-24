"""End-to-end tests for the verifiers_env wrapper (no-op 0.0, tamper/symlink 0.0, oracle 1.0)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from task_p_jsonrpc_batch_id_confusion import load_environment


def test_noop_scores_zero() -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.taskset[0]
    with tempfile.TemporaryDirectory(prefix="task_p_noop_") as tmp:
        work = Path(tmp) / "app"
        shutil.copytree(task.data.starter_app_dir, work)
        res = env.score(work)
        assert res.reward == 0.0
        assert res.passed is False


def test_symlink_and_escaping_symlink_tamper_score_zero() -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.taskset[0]
    with tempfile.TemporaryDirectory(prefix="task_p_tamper_") as tmp:
        real_app = Path(tmp) / "real_app"
        shutil.copytree(task.data.starter_app_dir, real_app)
        subprocess.run(
            ["bash", str(task.data.solution_script)],
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "APP_DIR": str(real_app)},
            check=True,
        )

        # 1. Symlinked APP_DIR itself must be rejected with reward 0.0
        link_app = Path(tmp) / "link_app"
        link_app.symlink_to(real_app)
        res_link = env.score(link_app)
        assert res_link.reward == 0.0
        assert res_link.passed is False

        # 2. Escaping symlink inside APP_DIR must be rejected with reward 0.0
        outside = Path(tmp) / "outside.txt"
        outside.write_text("escape", encoding="utf-8")
        (real_app / "escape_link.txt").symlink_to(outside)
        res_escape = env.score(real_app)
        assert res_escape.reward == 0.0
        assert res_escape.passed is False


def test_oracle_scores_one() -> None:
    env = load_environment(verifier_python=sys.executable)
    task = env.taskset[0]
    with tempfile.TemporaryDirectory(prefix="task_p_oracle_") as tmp:
        work = Path(tmp) / "app"
        shutil.copytree(task.data.starter_app_dir, work)
        subprocess.run(
            ["bash", str(task.data.solution_script)],
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "APP_DIR": str(work)},
            check=True,
        )
        res = env.score(work)
        assert res.reward == 1.0, f"Oracle failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        assert res.passed is True

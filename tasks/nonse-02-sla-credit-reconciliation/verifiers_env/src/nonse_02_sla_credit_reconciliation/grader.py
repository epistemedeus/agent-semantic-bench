"""Isolated black-box grader invoking Harbor 1.4 tests/test.sh."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
import tempfile


@dataclass(frozen=True)
class GradeResult:
    reward: float
    passed: bool
    returncode: int
    stdout: str
    stderr: str


def default_harbor_task_dir() -> Path:
    here = Path(__file__).resolve()
    candidate = here.parents[3] / "harbor_task"
    if candidate.is_dir():
        return candidate
    raise FileNotFoundError(f"Could not locate harbor_task directory relative to {here}")


def grade_workspace(
    app_dir: str | Path,
    harbor_task_dir: str | Path | None = None,
    verifier_python: str | Path | None = None,
    timeout_sec: float = 180.0,
    extra_env: dict[str, str] | None = None,
) -> GradeResult:
    """Grade a candidate workspace via the isolated Harbor test.sh harness.

    The candidate app_dir is NEVER placed on the verifier PYTHONPATH.
    extra_env lets isolation tests attempt environment spoofing.
    """
    task_dir = Path(harbor_task_dir).resolve() if harbor_task_dir else default_harbor_task_dir()
    test_sh = task_dir / "tests" / "test.sh"
    if not test_sh.is_file():
        raise FileNotFoundError(f"Verifier script not found: {test_sh}")

    app_path = os.path.abspath(str(app_dir))
    py_bin = os.path.abspath(str(verifier_python)) if verifier_python else sys.executable

    with tempfile.TemporaryDirectory(prefix="nonse02_verifier_") as log_dir:
        env = {
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "APP_DIR": app_path,
            "LOGS_DIR": log_dir,
            "VERIFIER_PYTHON": py_bin,
        }
        if extra_env:
            env.update(extra_env)
        proc = subprocess.run(
            ["bash", str(test_sh)],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        reward_file = Path(log_dir) / "reward.txt"
        reward = 0.0
        if reward_file.is_file():
            try:
                reward = float(reward_file.read_text(encoding="utf-8").strip())
            except ValueError:
                reward = 0.0
        passed = proc.returncode == 0 and reward == 1.0
        return GradeResult(
            reward=reward,
            passed=passed,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )

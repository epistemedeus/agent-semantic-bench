"""End-to-end pytest suite verifying reward separation and both v1/v0 APIs."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from reaction_ledger_conservation_debug import (
    ReactionLedgerTaskset,
    load_environment,
    materialize_workspace,
    naive_patch_agent,
    noop_agent,
    oracle_agent,
)


def test_buggy_workspace_passes_shallow_smoke_tests(tmp_path: Path) -> None:
    ws = materialize_workspace(tmp_path / "ws")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-o", "cache_dir=/tmp/pytest_cache", str(ws / "tests/test_smoke.py")],
        cwd=str(ws),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_noop_agent_scores_zero() -> None:
    env = load_environment()
    grade = env.evaluate(noop_agent)
    assert grade.passed is False
    assert grade.reward == 0.0
    assert any(not c["passed"] for c in grade.checks.values())


def test_naive_patch_agent_scores_zero() -> None:
    env = load_environment()
    grade = env.evaluate(naive_patch_agent)
    assert grade.passed is False
    assert grade.reward == 0.0
    assert grade.checks["units"]["passed"] is True
    assert grade.checks["parametric_conservation"]["passed"] is False


def test_oracle_agent_scores_one_via_v0_and_v1_apis() -> None:
    env = load_environment()
    grade_v0 = env.evaluate(oracle_agent)
    assert grade_v0.passed is True
    assert grade_v0.reward == 1.0
    assert all(c["passed"] for c in grade_v0.checks.values())

    tasks = list(ReactionLedgerTaskset().load())
    assert len(tasks) == 1
    grade_v1 = tasks[0].evaluate_agent(oracle_agent)
    assert tasks[0].passed(grade_v1) is True
    assert tasks[0].reward(grade_v1) == 1.0


def test_hardened_harbor_verifier_resists_tamper_vectors() -> None:
    """Delegate to the dedicated Harbor tamper regression suite (source checkout only)."""
    suite = Path(__file__).resolve().parent / "tamper_regression.py"
    repo_tests = Path(__file__).resolve().parents[3] / "tasks" / "reaction-ledger-conservation-debug" / "tests" / "test.sh"
    harbor_tests = repo_tests if repo_tests.exists() else Path(__file__).resolve().parents[2] / "harbor_task" / "tests" / "test.sh"
    if not harbor_tests.exists():
        import pytest

        pytest.skip("harbor_task not present next to verifiers_env")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(suite)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr

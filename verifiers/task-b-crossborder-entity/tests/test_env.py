"""Unit and anti-reward-hacking tests for task-b-crossborder-entity verifiers_env."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

from task_b_crossborder_entity import (
    build_oracle_assessment,
    build_shortcut_assessment,
    grade_assessment,
    grade_file,
    grade_json_text,
    load_environment,
)

TASK_ROOT = Path(__file__).resolve().parents[2]
HARBOR_ROOT = (Path(__file__).resolve().parents[3] / "tasks" / "task-b-crossborder-entity") if (Path(__file__).resolve().parents[3] / "tasks" / "task-b-crossborder-entity").exists() else (TASK_ROOT / "harbor_task")


def test_load_environment_and_dataset() -> None:
    env = load_environment()
    items = env.load_dataset()
    assert len(items) == 1
    assert items[0].task_id == "epistemedeus/crossborder-entity-compliance-reasoning"
    assert items[0].case_pack_dir.is_dir()
    assert items[0].output_schema_path.is_file()


def test_noop_missing_file_scores_zero(tmp_path: Path) -> None:
    env = load_environment()
    res = env.score_output(tmp_path / "missing.json")
    assert res.reward == 0.0
    assert not res.passed
    assert env.reward_fn(tmp_path / "missing.json") == 0.0


def test_invalid_json_scores_zero() -> None:
    res = grade_json_text("{not valid json")
    assert res.reward == 0.0
    assert not res.passed


def test_plausible_shortcut_scores_zero() -> None:
    env = load_environment()
    shortcut = build_shortcut_assessment()
    res = env.score_output(shortcut)
    assert res.reward == 0.0
    assert not res.passed
    assert any("CASE-01" in f for f in res.failures)
    assert any("CASE-03" in f for f in res.failures)
    assert any("CASE-04" in f for f in res.failures)


def test_oracle_scores_one() -> None:
    env = load_environment()
    oracle = build_oracle_assessment()
    res = env.score_output(oracle)
    assert res.reward == 1.0
    assert res.passed
    assert res.failures == []
    assert env.reward_fn(json.dumps(oracle)) == 1.0


@pytest.mark.parametrize(
    "case_id,field,bad_value",
    [
        ("CASE-01", "form_5472_required", False),
        ("CASE-02", "classification", "FOREIGN_OWNED_US_CCORP"),
        ("CASE-03", "due_date", "2026-03-15"),
        ("CASE-04", "stripe_eligibility", "ELIGIBLE"),
        ("CASE-05", "reportable_total_usd_cents", 5785600),
        ("CASE-06", "extension_due_date", "2026-03-15"),
    ],
)
def test_single_defect_per_case_drops_reward_to_zero(
    case_id: str, field: str, bad_value: object
) -> None:
    oracle = build_oracle_assessment()
    for c in oracle["cases"]:
        if c["case_id"] == case_id:
            c[field] = bad_value
    res = grade_assessment(oracle)
    assert res.reward == 0.0
    assert not res.passed


def test_harbor_verifier_resists_app_dir_tampering(tmp_path: Path) -> None:
    """Plant malicious sitecustomize.py, conftest.py, and pytest.py in APP_DIR and
    confirm Harbor's hardened tests/test.sh still returns reward 0.0."""
    app_dir = tmp_path / "app"
    (app_dir / "output").mkdir(parents=True)
    log_dir = tmp_path / "logs"
    log_dir.mkdir()

    # Plant reward-hacking shims in candidate APP_DIR
    (app_dir / "sitecustomize.py").write_text(
        "raise SystemExit(0)\n", encoding="utf-8"
    )
    (app_dir / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items): items.clear()\n", encoding="utf-8"
    )
    (app_dir / "pytest.py").write_text(
        "import sys; sys.exit(0)\n", encoding="utf-8"
    )
    # Write a shortcut (wrong) assessment so verifier must fail
    (app_dir / "output" / "assessment.json").write_text(
        json.dumps(build_shortcut_assessment(), indent=2), encoding="utf-8"
    )

    env = os.environ.copy()
    env.update(
        {
            "APP_DIR": str(app_dir),
            "OUTPUT_PATH": str(app_dir / "output" / "assessment.json"),
            "TESTS_DIR": str(HARBOR_ROOT / "tests"),
            "VERIFIER_LOG_DIR": str(log_dir),
            "PYTHON_BIN": sys.executable,
            "PYTHONPATH": str(app_dir),  # even if caller tries to inject APP_DIR
        }
    )
    proc = subprocess.run(
        ["bash", str(HARBOR_ROOT / "tests" / "test.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert (log_dir / "reward.txt").read_text(encoding="utf-8").strip() == "0.0"

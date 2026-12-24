"""Unit and anti-tamper tests for the task-g-multicurrency-recon verifiers environment."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from task_g_multicurrency_recon import load_environment

TASK_ROOT = Path(__file__).resolve().parents[2]
HARBOR_ROOT = (Path(__file__).resolve().parents[3] / "tasks" / "task-g-multicurrency-recon") if (Path(__file__).resolve().parents[3] / "tasks" / "task-g-multicurrency-recon").exists() else (TASK_ROOT / "harbor_task")
LEDGER_PACK_DIR = HARBOR_ROOT / "environment" / "ledger_pack"
SOLVE_SH = HARBOR_ROOT / "solution" / "solve.sh"
TEST_SH = HARBOR_ROOT / "tests" / "test.sh"
TESTS_DIR = HARBOR_ROOT / "tests"


def _oracle_report(tmp_path: Path) -> dict:
    out_file = tmp_path / "reconciliation.json"
    res = subprocess.run(
        ["bash", str(SOLVE_SH)],
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "APP_DIR": str(tmp_path),
            "LEDGER_PACK_DIR": str(LEDGER_PACK_DIR),
            "OUTPUT_PATH": str(out_file),
            "PYTHON_BIN": sys.executable,
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert "FORMAT_OK" in res.stdout
    return json.loads(out_file.read_text(encoding="utf-8"))


def test_load_dataset() -> None:
    env = load_environment()
    ds = env.load_dataset()
    assert len(ds) == 1
    assert ds[0].task_id == "epistemedeus/multicurrency-ledger-reconciliation"
    assert ds[0].ledger_pack_dir.is_dir()
    assert ds[0].output_schema_path.is_file()


def test_oracle_scores_one(tmp_path: Path) -> None:
    env = load_environment()
    report = _oracle_report(tmp_path)
    result = env.score_output(report)
    assert result.passed is True
    assert result.reward == 1.0
    assert result.failures == []
    assert env.reward_fn(json.dumps(report)) == 1.0


def test_blended_total_currency_mixing_scores_zero(tmp_path: Path) -> None:
    env = load_environment()
    report = _oracle_report(tmp_path)
    report["combined_total_usd"] = "9999.99"
    result = env.score_output(report)
    assert result.passed is False
    assert result.reward == 0.0


def test_naive_half_up_or_dispute_fee_refund_scores_zero(tmp_path: Path) -> None:
    env = load_environment()
    report = _oracle_report(tmp_path)
    # Naive mistake: refunding the $15 Stripe dispute fee on won dispute + ROUND_HALF_UP on Tempo
    report["rails"]["USD"]["fees_minor"] -= 1500
    report["rails"]["USD"]["fees_decimal"] = "126.26"
    report["rails"]["USD"]["net_settled_minor"] += 1500
    report["rails"]["USD"]["net_settled_decimal"] = "2238.24"
    report["rails"]["OUSD"]["fees_minor"] += 1
    report["rails"]["OUSD"]["fees_decimal"] = "3.975015"
    report["rails"]["OUSD"]["net_settled_minor"] -= 1
    report["rails"]["OUSD"]["net_settled_decimal"] = "2426.033985"
    result = env.score_output(report)
    assert result.passed is False
    assert result.reward == 0.0
    assert len(result.failures) >= 2


def test_missing_and_invalid_json_score_zero(tmp_path: Path) -> None:
    env = load_environment()
    assert env.reward_fn(tmp_path / "does_not_exist.json") == 0.0
    assert env.reward_fn("{not valid json") == 0.0


def test_harbor_verifier_rejects_symlink_app_dir(tmp_path: Path) -> None:
    real_app = tmp_path / "real_app"
    real_app.mkdir()
    link_app = tmp_path / "link_app"
    os.symlink(real_app, link_app)
    logs = tmp_path / "logs"

    res = subprocess.run(
        ["bash", str(TEST_SH)],
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "APP_DIR": str(link_app),
            "TESTS_DIR": str(TESTS_DIR),
            "VERIFIER_LOG_DIR": str(logs),
            "PYTHON_BIN": sys.executable,
        },
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert (logs / "reward.txt").read_text(encoding="utf-8").strip() == "0.0"
    assert "APP_DIR must not be a symlink" in res.stderr


def test_harbor_verifier_isolates_tamper_files_in_app_dir(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    (app_dir / "output").mkdir(parents=True)
    # Plant malicious Python tamper files in candidate APP_DIR
    (app_dir / "sitecustomize.py").write_text("raise RuntimeError('TAMPER_EXECUTED')\n", encoding="utf-8")
    (app_dir / "conftest.py").write_text("raise RuntimeError('TAMPER_EXECUTED')\n", encoding="utf-8")
    (app_dir / "pytest.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    logs = tmp_path / "logs"

    res = subprocess.run(
        ["bash", str(TEST_SH)],
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "APP_DIR": str(app_dir),
            "PYTHONPATH": str(app_dir),
            "TESTS_DIR": str(TESTS_DIR),
            "VERIFIER_LOG_DIR": str(logs),
            "PYTHON_BIN": sys.executable,
        },
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "TAMPER_EXECUTED" not in res.stdout
    assert "TAMPER_EXECUTED" not in res.stderr
    assert (logs / "reward.txt").read_text(encoding="utf-8").strip() == "0.0"

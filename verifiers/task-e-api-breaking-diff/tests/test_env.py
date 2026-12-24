"""Unit tests for the task-e-api-breaking-diff verifiers environment."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from task_e_api_breaking_diff import load_environment

TASK_ROOT = Path(__file__).resolve().parents[2]
HARBOR_ROOT = (Path(__file__).resolve().parents[3] / "tasks" / "task-e-api-breaking-diff") if (Path(__file__).resolve().parents[3] / "tasks" / "task-e-api-breaking-diff").exists() else (TASK_ROOT / "harbor_task")
SPEC_PACK_DIR = HARBOR_ROOT / "environment" / "spec_pack"
SOLVE_SH = HARBOR_ROOT / "solution" / "solve.sh"


def _oracle_report(tmp_path: Path) -> dict:
    out_file = tmp_path / "migration_impact.json"
    res = subprocess.run(
        ["bash", str(SOLVE_SH)],
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "APP_DIR": str(tmp_path),
            "SPEC_PACK_DIR": str(SPEC_PACK_DIR),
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
    assert ds[0].task_id == "epistemedeus/api-mcp-semantic-breaking-diff"
    assert ds[0].spec_pack_dir.is_dir()
    assert ds[0].output_schema_path.is_file()


def test_oracle_scores_one(tmp_path: Path) -> None:
    env = load_environment()
    report = _oracle_report(tmp_path)
    result = env.score_output(report)
    assert result.passed is True
    assert result.reward == 1.0
    assert result.failures == []
    assert env.reward_fn(json.dumps(report)) == 1.0


def test_naive_structural_diff_scores_zero(tmp_path: Path) -> None:
    env = load_environment()
    report = _oracle_report(tmp_path)
    # Remove silent semantic breaks (unit flip, pagination cursor, MCP readOnlyHint, changelog 409)
    silent_ids = {
        "openapi:components.schemas.TelemetryWindow.properties.timeout_window:unit_changed",
        "openapi:paths./v2/events.get.parameters.cursor:pagination_semantics_changed",
        "mcp:tools.ledger_reconcile.annotations:mcp_annotation_safety_regression",
        "changelog:paths./v2/payouts.post.responses.duplicate_idempotency_key:error_contract_changed",
    }
    report["breaking_changes"] = [bc for bc in report["breaking_changes"] if bc["id"] not in silent_ids]
    report["summary"]["total_breaking_changes"] = len(report["breaking_changes"])
    result = env.score_output(report)
    assert result.passed is False
    assert result.reward == 0.0
    assert len(result.failures) >= 2


def test_decoy_false_positive_scores_zero(tmp_path: Path) -> None:
    env = load_environment()
    report = _oracle_report(tmp_path)
    report["non_breaking_decoys_verified"] = report["non_breaking_decoys_verified"][:-1]
    report["summary"]["total_non_breaking_decoys_verified"] = len(report["non_breaking_decoys_verified"])
    result = env.score_output(report)
    assert result.passed is False
    assert result.reward == 0.0


def test_missing_file_and_invalid_json_score_zero(tmp_path: Path) -> None:
    env = load_environment()
    assert env.reward_fn(tmp_path / "does_not_exist.json") == 0.0
    assert env.reward_fn("{not valid json") == 0.0

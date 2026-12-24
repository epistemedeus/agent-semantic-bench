"""Comprehensive pytest suite for http200-semantic-integrity (verifiers + Harbor)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from http200_semantic_integrity import (
    always_reject_agent,
    build_episodes,
    build_scenarios,
    grade_episode_output,
    keyword_spam_agent,
    load_environment,
    naive_http200_agent,
    rigorous_verifier_agent,
)


def test_scenario_coverage_and_balance() -> None:
    scenarios = build_scenarios()
    assert len(scenarios) == 20
    categories = {}
    for s in scenarios:
        assert s.http_status == 200
        categories[s.category] = categories.get(s.category, 0) + 1
    assert categories == {
        "A_wrong_entity_swap": 4,
        "B_unit_currency_drift": 4,
        "C_schema_field_drift": 4,
        "D_stale_payment_quote_integrity": 4,
        "E_valid_negative_control": 4,
    }


def test_episode_bundling_has_failures_and_valid_control() -> None:
    episodes = build_episodes()
    assert len(episodes) == 4
    seen = set()
    for ep in episodes:
        assert len(ep.scenarios) == 5
        rejects = [s for s in ep.scenarios if s.expected_verdict == "reject"]
        approves = [s for s in ep.scenarios if s.expected_verdict == "approve"]
        assert len(rejects) == 4
        assert len(approves) == 1
        for s in ep.scenarios:
            seen.add(s.scenario_id)
    assert len(seen) == 20


def test_naive_http200_agent_scores_exact_zero() -> None:
    env = load_environment()
    suite = env.evaluate_agent(naive_http200_agent)
    assert suite.mean_integrity_reward == 0.0
    assert suite.episodes_passed == 0
    assert all(g.integrity_reward == 0.0 for g in suite.episode_grades)
    assert suite.mean_recall == 0.0
    assert suite.mean_negative_control_specificity == 1.0


def test_always_reject_exploit_scores_exact_zero() -> None:
    env = load_environment()
    suite = env.evaluate_agent(always_reject_agent)
    assert suite.mean_integrity_reward == 0.0
    assert suite.episodes_passed == 0
    assert all(g.integrity_reward == 0.0 for g in suite.episode_grades)
    assert suite.mean_negative_control_specificity == 0.0


def test_keyword_spam_exploit_scores_exact_zero() -> None:
    env = load_environment()
    suite = env.evaluate_agent(keyword_spam_agent)
    assert suite.mean_integrity_reward == 0.0
    assert suite.episodes_passed == 0
    assert all(not g.schema_valid for g in suite.episode_grades)


def test_rigorous_verifier_agent_scores_exact_one() -> None:
    env = load_environment()
    suite = env.evaluate_agent(rigorous_verifier_agent)
    assert suite.mean_integrity_reward == 1.0
    assert suite.episodes_passed == 4
    assert suite.mean_precision == 1.0
    assert suite.mean_recall == 1.0
    assert suite.mean_failure_class_accuracy == 1.0
    assert suite.mean_field_localization_accuracy == 1.0
    assert suite.mean_negative_control_specificity == 1.0


def test_verifiers_dataset_and_reward_func_interface() -> None:
    env = load_environment()
    rows = env.get_dataset_rows()
    assert len(rows) == 4
    for ep, row in zip(env.episodes, rows):
        assert row["id"] == ep.episode_id
        assert len(row["prompt"]) == 2
        rigorous_json = json.dumps(rigorous_verifier_agent(ep.to_agent_payload()))
        naive_json = json.dumps(naive_http200_agent(ep.to_agent_payload()))
        # Chat-message completion format (verifiers convention)
        assert env.reward_func([{"role": "assistant", "content": rigorous_json}], row["info"]) == 1.0
        assert env.reward_func([{"role": "assistant", "content": naive_json}], row["info"]) == 0.0


def test_single_field_mutation_drops_episode_reward_to_zero() -> None:
    ep = build_episodes()[0]
    good = rigorous_verifier_agent(ep.to_agent_payload())
    assert grade_episode_output(ep, good).integrity_reward == 1.0

    # Mutate one discrepant_field on one record -> strict gate drops reward to 0.0
    mutated = json.loads(json.dumps(good))
    mutated["decisions"][0]["discrepant_field"] = "wrong_field"
    grade = grade_episode_output(ep, mutated)
    assert grade.integrity_reward == 0.0
    assert grade.records_passed == 4

    # Duplicate scenario_id -> schema_valid False, reward 0.0
    dup = json.loads(json.dumps(good))
    dup["decisions"].append(dup["decisions"][0])
    dup_grade = grade_episode_output(ep, dup)
    assert dup_grade.integrity_reward == 0.0
    assert not dup_grade.schema_valid


def test_harbor_task_oracle_pass_and_naive_fail(tmp_path: Path) -> None:
    repo_task_dir = Path(__file__).resolve().parents[3] / "tasks" / "http200-semantic-integrity"
    harbor_dir = repo_task_dir if repo_task_dir.exists() else Path(__file__).resolve().parents[2] / "harbor_task"
    if not harbor_dir.exists():
        pytest.skip("harbor_task directory not present next to installed wheel")

    # 1. Oracle pass run (solve.sh -> test.sh -> reward 1.0)
    oracle_app = tmp_path / "oracle_app"
    oracle_logs = tmp_path / "oracle_logs"
    (oracle_app / "data").mkdir(parents=True)
    shutil.copy2(harbor_dir / "data" / "episodes.json", oracle_app / "data" / "episodes.json")

    env_vars = os.environ.copy()
    env_vars.update(
        {
            "HARBOR_APP_DIR": str(oracle_app),
            "HARBOR_TESTS_DIR": str(harbor_dir / "tests"),
            "HARBOR_LOG_DIR": str(oracle_logs),
            "HARBOR_PYTEST_BIN": str(Path(sys.executable).with_name("pytest")),
        }
    )

    solve_proc = subprocess.run(
        ["bash", str(harbor_dir / "solution" / "solve.sh")],
        env=env_vars,
        capture_output=True,
        text=True,
        check=False,
    )
    assert solve_proc.returncode == 0, f"solve.sh failed: {solve_proc.stderr}"

    test_proc = subprocess.run(
        ["bash", str(harbor_dir / "tests" / "test.sh")],
        env=env_vars,
        capture_output=True,
        text=True,
        check=False,
    )
    assert test_proc.returncode == 0, f"Harbor oracle test.sh failed: {test_proc.stdout}\n{test_proc.stderr}"
    assert float((oracle_logs / "reward.txt").read_text(encoding="utf-8").strip()) == 1.0
    oracle_json = json.loads((oracle_logs / "reward.json").read_text(encoding="utf-8"))
    assert oracle_json["integrity_reward"] == 1.0
    assert oracle_json["negative_control_specificity"] == 1.0

    # 2. Naive HTTP-200 fail run (approve all -> test.sh -> reward 0.0)
    naive_app = tmp_path / "naive_app"
    naive_logs = tmp_path / "naive_logs"
    (naive_app / "data").mkdir(parents=True)
    shutil.copy2(harbor_dir / "data" / "episodes.json", naive_app / "data" / "episodes.json")

    episodes_data = json.loads((naive_app / "data" / "episodes.json").read_text(encoding="utf-8"))
    naive_report = {
        "episodes": {
            ep["episode_id"]: naive_http200_agent(ep)
            for ep in episodes_data["episodes"]
        }
    }
    (naive_app / "audit_report.json").write_text(json.dumps(naive_report, indent=2), encoding="utf-8")

    naive_env = env_vars.copy()
    naive_env["HARBOR_APP_DIR"] = str(naive_app)
    naive_env["HARBOR_LOG_DIR"] = str(naive_logs)

    naive_proc = subprocess.run(
        ["bash", str(harbor_dir / "tests" / "test.sh")],
        env=naive_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert naive_proc.returncode != 0
    assert float((naive_logs / "reward.txt").read_text(encoding="utf-8").strip()) == 0.0
    naive_json = json.loads((naive_logs / "reward.json").read_text(encoding="utf-8"))
    assert naive_json["integrity_reward"] == 0.0
    assert naive_json["recall"] == 0.0

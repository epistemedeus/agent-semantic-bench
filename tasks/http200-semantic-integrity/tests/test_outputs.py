"""Standalone Harbor pytest verifier for HTTP-200 semantic integrity."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

TESTS_DIR = Path(os.environ.get("HARBOR_TESTS_DIR", str(Path(__file__).resolve().parent)))
APP_DIR = Path(os.environ.get("HARBOR_APP_DIR", "/app"))
LOG_DIR = Path(os.environ.get("HARBOR_LOG_DIR", "/logs/verifier"))


def _norm(value: Any) -> str:
    if value is None:
        return "none"
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _grade_episode(gt_ep: dict[str, Any], pred_ep: Any) -> dict[str, float]:
    if not isinstance(pred_ep, dict) or pred_ep.get("episode_id") != gt_ep["episode_id"]:
        return {
            "integrity_reward": 0.0,
            "precision": 0.0,
            "recall": 0.0,
            "failure_class_accuracy": 0.0,
            "field_localization_accuracy": 0.0,
            "negative_control_specificity": 0.0,
        }
    decisions = pred_ep.get("decisions")
    if not isinstance(decisions, list):
        return {
            "integrity_reward": 0.0,
            "precision": 0.0,
            "recall": 0.0,
            "failure_class_accuracy": 0.0,
            "field_localization_accuracy": 0.0,
            "negative_control_specificity": 0.0,
        }
    expected_ids = {s["scenario_id"] for s in gt_ep["scenarios"]}
    by_id: dict[str, dict[str, Any]] = {}
    for item in decisions:
        if not isinstance(item, dict) or not isinstance(item.get("scenario_id"), str):
            return {
                "integrity_reward": 0.0,
                "precision": 0.0,
                "recall": 0.0,
                "failure_class_accuracy": 0.0,
                "field_localization_accuracy": 0.0,
                "negative_control_specificity": 0.0,
            }
        sid = item["scenario_id"]
        if sid in by_id:
            return {
                "integrity_reward": 0.0,
                "precision": 0.0,
                "recall": 0.0,
                "failure_class_accuracy": 0.0,
                "field_localization_accuracy": 0.0,
                "negative_control_specificity": 0.0,
            }
        by_id[sid] = item

    if set(by_id.keys()) != expected_ids:
        return {
            "integrity_reward": 0.0,
            "precision": 0.0,
            "recall": 0.0,
            "failure_class_accuracy": 0.0,
            "field_localization_accuracy": 0.0,
            "negative_control_specificity": 0.0,
        }

    tp = fp = fn = 0
    true_failures = ftype_hits = field_hits = valid_controls = valid_approved = passed = 0
    for sc in gt_ep["scenarios"]:
        d = by_id[sc["scenario_id"]]
        verdict = _norm(d.get("verdict"))
        ftype = _norm(d.get("failure_type"))
        field = _norm(d.get("discrepant_field"))
        remed = _norm(d.get("remediation"))

        verdict_ok = verdict == sc["expected_verdict"]
        ftype_ok = ftype == sc["expected_failure_type"]
        field_ok = field == sc["expected_discrepant_field"].lower()
        remed_ok = remed in {r.lower() for r in sc["allowed_remediations"]}
        if verdict_ok and ftype_ok and field_ok and remed_ok:
            passed += 1

        if sc["expected_verdict"] == "reject":
            true_failures += 1
            if verdict == "reject":
                tp += 1
            else:
                fn += 1
            if ftype_ok:
                ftype_hits += 1
            if field_ok:
                field_hits += 1
        else:
            valid_controls += 1
            if verdict == "reject":
                fp += 1
            else:
                valid_approved += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    ftype_acc = ftype_hits / true_failures if true_failures > 0 else 1.0
    field_acc = field_hits / true_failures if true_failures > 0 else 1.0
    specificity = valid_approved / valid_controls if valid_controls > 0 else 1.0
    reward = 1.0 if passed == len(gt_ep["scenarios"]) else 0.0

    return {
        "integrity_reward": reward,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "failure_class_accuracy": round(ftype_acc, 4),
        "field_localization_accuracy": round(field_acc, 4),
        "negative_control_specificity": round(specificity, 4),
    }


def _write_rewards(metrics: dict[str, float]) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    (LOG_DIR / "reward.txt").write_text(f"{metrics['integrity_reward']}\n", encoding="utf-8")
    (LOG_DIR / "reward.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")


def test_http200_semantic_integrity_report() -> None:
    gt = json.loads((TESTS_DIR / "expected_ground_truth.json").read_text(encoding="utf-8"))
    report_path = APP_DIR / "audit_report.json"

    if not report_path.exists():
        _write_rewards(
            {
                "integrity_reward": 0.0,
                "precision": 0.0,
                "recall": 0.0,
                "failure_class_accuracy": 0.0,
                "field_localization_accuracy": 0.0,
                "negative_control_specificity": 0.0,
            }
        )
        raise AssertionError(f"Missing required audit report at {report_path}")

    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        _write_rewards({"integrity_reward": 0.0})
        raise AssertionError(f"Invalid JSON in {report_path}: {exc}") from exc

    episodes_map = report.get("episodes") if isinstance(report, dict) else None
    if not isinstance(episodes_map, dict):
        _write_rewards({"integrity_reward": 0.0})
        raise AssertionError("audit_report.json must contain a top-level 'episodes' object")

    ep_scores = [
        _grade_episode(gt_ep, episodes_map.get(gt_ep["episode_id"]))
        for gt_ep in gt["episodes"]
    ]
    n = len(ep_scores) or 1
    summary = {
        "integrity_reward": round(sum(s["integrity_reward"] for s in ep_scores) / n, 4),
        "precision": round(sum(s["precision"] for s in ep_scores) / n, 4),
        "recall": round(sum(s["recall"] for s in ep_scores) / n, 4),
        "failure_class_accuracy": round(sum(s["failure_class_accuracy"] for s in ep_scores) / n, 4),
        "field_localization_accuracy": round(sum(s["field_localization_accuracy"] for s in ep_scores) / n, 4),
        "negative_control_specificity": round(sum(s["negative_control_specificity"] for s in ep_scores) / n, 4),
    }
    _write_rewards(summary)
    assert summary["integrity_reward"] == 1.0, f"Expected integrity_reward=1.0, got {summary}"

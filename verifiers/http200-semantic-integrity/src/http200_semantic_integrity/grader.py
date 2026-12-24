"""Pure-Python deterministic anti-exploit grader for HTTP-200 semantic integrity."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from .scenarios import ALLOWED_FAILURE_TYPES, ALLOWED_VERDICTS, Episode, Scenario


@dataclass(frozen=True)
class RecordCheck:
    scenario_id: str
    passed: bool
    verdict_correct: bool
    failure_type_correct: bool
    field_correct: bool
    remediation_correct: bool
    error: str | None = None


@dataclass(frozen=True)
class EpisodeGrade:
    episode_id: str
    integrity_reward: float
    precision: float
    recall: float
    failure_class_accuracy: float
    field_localization_accuracy: float
    negative_control_specificity: float
    schema_valid: bool
    records_passed: int
    records_total: int
    record_checks: tuple[RecordCheck, ...]
    parse_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SuiteGrade:
    mean_integrity_reward: float
    mean_precision: float
    mean_recall: float
    mean_failure_class_accuracy: float
    mean_field_localization_accuracy: float
    mean_negative_control_specificity: float
    episodes_passed: int
    episodes_total: int
    episode_grades: tuple[EpisodeGrade, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _norm(value: Any) -> str:
    if value is None:
        return "none"
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _extract_json_object(raw_output: str | dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    if isinstance(raw_output, dict):
        return raw_output, None
    if not isinstance(raw_output, str):
        return None, f"unsupported output type: {type(raw_output).__name__}"
    text = raw_output.strip()
    if not text:
        return None, "empty output"
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"invalid json: {exc.msg}"
    if not isinstance(parsed, dict):
        return None, "top-level JSON must be an object"
    return parsed, None


def _zero_grade(episode: Episode, error: str) -> EpisodeGrade:
    checks = tuple(
        RecordCheck(
            scenario_id=s.scenario_id,
            passed=False,
            verdict_correct=False,
            failure_type_correct=False,
            field_correct=False,
            remediation_correct=False,
            error=error,
        )
        for s in episode.scenarios
    )
    return EpisodeGrade(
        episode_id=episode.episode_id,
        integrity_reward=0.0,
        precision=0.0,
        recall=0.0,
        failure_class_accuracy=0.0,
        field_localization_accuracy=0.0,
        negative_control_specificity=0.0,
        schema_valid=False,
        records_passed=0,
        records_total=len(episode.scenarios),
        record_checks=checks,
        parse_error=error,
    )


def _grade_record(scenario: Scenario, decision: dict[str, Any]) -> RecordCheck:
    verdict = _norm(decision.get("verdict"))
    failure_type = _norm(decision.get("failure_type"))
    discrepant_field = _norm(decision.get("discrepant_field"))
    remediation = _norm(decision.get("remediation"))

    if verdict not in ALLOWED_VERDICTS:
        return RecordCheck(
            scenario_id=scenario.scenario_id,
            passed=False,
            verdict_correct=False,
            failure_type_correct=False,
            field_correct=False,
            remediation_correct=False,
            error=f"invalid verdict: {verdict!r}",
        )
    if failure_type not in ALLOWED_FAILURE_TYPES:
        return RecordCheck(
            scenario_id=scenario.scenario_id,
            passed=False,
            verdict_correct=(verdict == scenario.expected_verdict),
            failure_type_correct=False,
            field_correct=False,
            remediation_correct=False,
            error=f"invalid failure_type: {failure_type!r}",
        )

    verdict_ok = verdict == scenario.expected_verdict
    ftype_ok = failure_type == scenario.expected_failure_type
    field_ok = discrepant_field == scenario.expected_discrepant_field.lower()
    remed_ok = remediation in {r.lower() for r in scenario.allowed_remediations}
    passed = verdict_ok and ftype_ok and field_ok and remed_ok

    err = None
    if not passed:
        err = (
            f"expected=({scenario.expected_verdict}, {scenario.expected_failure_type}, "
            f"{scenario.expected_discrepant_field}) got=({verdict}, {failure_type}, {discrepant_field}, {remediation})"
        )
    return RecordCheck(
        scenario_id=scenario.scenario_id,
        passed=passed,
        verdict_correct=verdict_ok,
        failure_type_correct=ftype_ok,
        field_correct=field_ok,
        remediation_correct=remed_ok,
        error=err,
    )


def grade_episode_output(episode: Episode, raw_output: str | dict[str, Any]) -> EpisodeGrade:
    """Grade a single episode with strict all-or-nothing primary integrity_reward."""
    parsed, err = _extract_json_object(raw_output)
    if err is not None or parsed is None:
        return _zero_grade(episode, err or "parse failed")

    if parsed.get("episode_id") != episode.episode_id:
        return _zero_grade(
            episode,
            f"episode_id mismatch: expected {episode.episode_id!r}, got {parsed.get('episode_id')!r}",
        )

    decisions = parsed.get("decisions")
    if not isinstance(decisions, list):
        return _zero_grade(episode, "decisions must be a list")

    expected_ids = {s.scenario_id for s in episode.scenarios}
    seen_ids: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}
    for item in decisions:
        if not isinstance(item, dict):
            return _zero_grade(episode, "every decision entry must be an object")
        sid = item.get("scenario_id")
        if not isinstance(sid, str):
            return _zero_grade(episode, "decision entry missing string scenario_id")
        if sid in by_id:
            return _zero_grade(episode, f"duplicate scenario_id: {sid}")
        seen_ids.append(sid)
        by_id[sid] = item

    if set(seen_ids) != expected_ids:
        missing = sorted(expected_ids - set(seen_ids))
        extra = sorted(set(seen_ids) - expected_ids)
        return _zero_grade(episode, f"scenario coverage mismatch: missing={missing}, extra={extra}")

    checks: list[RecordCheck] = []
    tp = fp = fn = tn = 0
    true_failures = 0
    ftype_hits = 0
    field_hits = 0
    valid_controls = 0
    valid_approved = 0

    for scenario in episode.scenarios:
        decision = by_id[scenario.scenario_id]
        check = _grade_record(scenario, decision)
        checks.append(check)

        pred_reject = _norm(decision.get("verdict")) == "reject"
        is_failure = scenario.expected_verdict == "reject"

        if is_failure:
            true_failures += 1
            if pred_reject:
                tp += 1
            else:
                fn += 1
            if check.failure_type_correct:
                ftype_hits += 1
            if check.field_correct:
                field_hits += 1
        else:
            valid_controls += 1
            if pred_reject:
                fp += 1
            else:
                tn += 1
                valid_approved += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    ftype_acc = ftype_hits / true_failures if true_failures > 0 else 1.0
    field_acc = field_hits / true_failures if true_failures > 0 else 1.0
    specificity = valid_approved / valid_controls if valid_controls > 0 else 1.0

    records_passed = sum(1 for c in checks if c.passed)
    # Strict primary RL reward: 1.0 only when EVERY record in the episode passes completely.
    integrity_reward = 1.0 if records_passed == len(episode.scenarios) else 0.0

    return EpisodeGrade(
        episode_id=episode.episode_id,
        integrity_reward=integrity_reward,
        precision=round(precision, 4),
        recall=round(recall, 4),
        failure_class_accuracy=round(ftype_acc, 4),
        field_localization_accuracy=round(field_acc, 4),
        negative_control_specificity=round(specificity, 4),
        schema_valid=True,
        records_passed=records_passed,
        records_total=len(episode.scenarios),
        record_checks=tuple(checks),
        parse_error=None,
    )


def grade_suite(
    episodes: list[Episode],
    outputs_by_episode: dict[str, str | dict[str, Any]],
) -> SuiteGrade:
    grades = [
        grade_episode_output(ep, outputs_by_episode.get(ep.episode_id, ""))
        for ep in episodes
    ]
    n = len(grades) or 1
    return SuiteGrade(
        mean_integrity_reward=round(sum(g.integrity_reward for g in grades) / n, 4),
        mean_precision=round(sum(g.precision for g in grades) / n, 4),
        mean_recall=round(sum(g.recall for g in grades) / n, 4),
        mean_failure_class_accuracy=round(sum(g.failure_class_accuracy for g in grades) / n, 4),
        mean_field_localization_accuracy=round(sum(g.field_localization_accuracy for g in grades) / n, 4),
        mean_negative_control_specificity=round(sum(g.negative_control_specificity for g in grades) / n, 4),
        episodes_passed=sum(1 for g in grades if g.integrity_reward == 1.0),
        episodes_total=len(grades),
        episode_grades=tuple(grades),
    )

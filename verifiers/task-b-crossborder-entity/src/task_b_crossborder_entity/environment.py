"""verifiers-compatible environment wrapper for Task B (Cross-Border Entity Compliance)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .grader import GradeResult, grade_assessment, grade_file, grade_json_text

import os

def _resolve_task_root() -> Path:
    env_root = os.environ.get("AGENT_SEMANTIC_BENCH_TASKS_DIR")
    if env_root:
        cand = Path(env_root) / "task-b-crossborder-entity"
        if cand.is_dir():
            return cand
    here = Path(__file__).resolve()
    for cand in (
        here.parents[4] / "tasks" / "task-b-crossborder-entity" if len(here.parents) > 4 else None,
        here.parents[3] / "harbor_task" if len(here.parents) > 3 else None,
        Path.cwd() / "tasks" / "task-b-crossborder-entity",
    ):
        if cand is not None and cand.is_dir():
            return cand
    return Path.cwd() / "tasks" / "task-b-crossborder-entity"

_TASK_ROOT = _resolve_task_root()
DEFAULT_CASE_PACK_DIR = _TASK_ROOT / "environment" / "case_pack"
DEFAULT_INSTRUCTION_PATH = _TASK_ROOT / "instruction.md"


@dataclass(frozen=True)
class CrossBorderTaskItem:
    task_id: str
    prompt: str
    case_pack_dir: Path
    output_schema_path: Path


class CrossBorderComplianceEnv:
    """Deterministic single-task / dataset environment compatible with verifiers."""

    name: str = "task-b-crossborder-entity"
    schema_version: str = "1.4"

    def __init__(
        self,
        case_pack_dir: str | Path | None = None,
        instruction_path: str | Path | None = None,
    ) -> None:
        self.case_pack_dir = Path(case_pack_dir) if case_pack_dir else DEFAULT_CASE_PACK_DIR
        self.instruction_path = Path(instruction_path) if instruction_path else DEFAULT_INSTRUCTION_PATH

    def load_dataset(self) -> list[CrossBorderTaskItem]:
        prompt = (
            self.instruction_path.read_text(encoding="utf-8")
            if self.instruction_path.is_file()
            else "Analyze /app/case_pack/ and write /app/output/assessment.json."
        )
        return [
            CrossBorderTaskItem(
                task_id="epistemedeus/crossborder-entity-compliance-reasoning",
                prompt=prompt,
                case_pack_dir=self.case_pack_dir,
                output_schema_path=self.case_pack_dir / "output_schema.json",
            )
        ]

    def score_output(self, output: str | dict[str, Any] | Path) -> GradeResult:
        if isinstance(output, Path):
            return grade_file(output)
        if isinstance(output, dict):
            return grade_assessment(output)
        if isinstance(output, str):
            return grade_json_text(output)
        return GradeResult(reward=0.0, passed=False, failures=["Unsupported output type"])

    def reward_fn(self, completion: str | dict[str, Any] | Path, **_kwargs: Any) -> float:
        return self.score_output(completion).reward


def load_environment(
    case_pack_dir: str | Path | None = None,
    instruction_path: str | Path | None = None,
    **_kwargs: Any,
) -> CrossBorderComplianceEnv:
    """Standard verifiers entry point."""
    return CrossBorderComplianceEnv(
        case_pack_dir=case_pack_dir,
        instruction_path=instruction_path,
    )

"""verifiers-compatible environment wrapper for Task E (API & MCP Semantic Breaking Diff)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .grader import GradeResult, grade_file, grade_json_text, grade_report

import os

def _resolve_task_root() -> Path:
    env_root = os.environ.get("AGENT_SEMANTIC_BENCH_TASKS_DIR")
    if env_root:
        cand = Path(env_root) / "task-e-api-breaking-diff"
        if cand.is_dir():
            return cand
    here = Path(__file__).resolve()
    for cand in (
        here.parents[4] / "tasks" / "task-e-api-breaking-diff" if len(here.parents) > 4 else None,
        here.parents[3] / "harbor_task" if len(here.parents) > 3 else None,
        Path.cwd() / "tasks" / "task-e-api-breaking-diff",
    ):
        if cand is not None and cand.is_dir():
            return cand
    return Path.cwd() / "tasks" / "task-e-api-breaking-diff"

_TASK_ROOT = _resolve_task_root()
DEFAULT_SPEC_PACK_DIR = _TASK_ROOT / "environment" / "spec_pack"
DEFAULT_INSTRUCTION_PATH = _TASK_ROOT / "instruction.md"


@dataclass(frozen=True)
class ApiDiffTaskItem:
    task_id: str
    prompt: str
    spec_pack_dir: Path
    output_schema_path: Path


class ApiBreakingDiffEnv:
    """Deterministic single-task / dataset environment compatible with verifiers."""

    name: str = "task-e-api-breaking-diff"
    schema_version: str = "1.4"

    def __init__(
        self,
        spec_pack_dir: str | Path | None = None,
        instruction_path: str | Path | None = None,
    ) -> None:
        self.spec_pack_dir = Path(spec_pack_dir) if spec_pack_dir else DEFAULT_SPEC_PACK_DIR
        self.instruction_path = Path(instruction_path) if instruction_path else DEFAULT_INSTRUCTION_PATH

    def load_dataset(self) -> list[ApiDiffTaskItem]:
        prompt = (
            self.instruction_path.read_text(encoding="utf-8")
            if self.instruction_path.is_file()
            else "Analyze /app/spec_pack/ and write /app/output/migration_impact.json."
        )
        return [
            ApiDiffTaskItem(
                task_id="epistemedeus/api-mcp-semantic-breaking-diff",
                prompt=prompt,
                spec_pack_dir=self.spec_pack_dir,
                output_schema_path=self.spec_pack_dir / "output_schema.json",
            )
        ]

    def score_output(self, output: str | dict[str, Any] | Path) -> GradeResult:
        if isinstance(output, Path):
            return grade_file(output)
        if isinstance(output, dict):
            return grade_report(output)
        if isinstance(output, str):
            return grade_json_text(output)
        return GradeResult(reward=0.0, passed=False, failures=["Unsupported output type"])

    def reward_fn(self, completion: str | dict[str, Any] | Path, **_kwargs: Any) -> float:
        return self.score_output(completion).reward


def load_environment(
    spec_pack_dir: str | Path | None = None,
    instruction_path: str | Path | None = None,
    **_kwargs: Any,
) -> ApiBreakingDiffEnv:
    """Standard verifiers entry point."""
    return ApiBreakingDiffEnv(
        spec_pack_dir=spec_pack_dir,
        instruction_path=instruction_path,
    )

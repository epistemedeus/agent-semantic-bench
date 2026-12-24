"""verifiers-compatible environment wrapper for Task G (Multi-Rail Ledger Reconciliation)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .grader import GradeResult, grade_file, grade_json_text, grade_report

import os

def _resolve_task_root() -> Path:
    env_root = os.environ.get("AGENT_SEMANTIC_BENCH_TASKS_DIR")
    if env_root:
        cand = Path(env_root) / "task-g-multicurrency-recon"
        if cand.is_dir():
            return cand
    here = Path(__file__).resolve()
    for cand in (
        here.parents[4] / "tasks" / "task-g-multicurrency-recon" if len(here.parents) > 4 else None,
        here.parents[3] / "harbor_task" if len(here.parents) > 3 else None,
        Path.cwd() / "tasks" / "task-g-multicurrency-recon",
    ):
        if cand is not None and cand.is_dir():
            return cand
    return Path.cwd() / "tasks" / "task-g-multicurrency-recon"

_TASK_ROOT = _resolve_task_root()
DEFAULT_LEDGER_PACK_DIR = _TASK_ROOT / "environment" / "ledger_pack"
DEFAULT_INSTRUCTION_PATH = _TASK_ROOT / "instruction.md"


@dataclass(frozen=True)
class ReconTaskItem:
    task_id: str
    prompt: str
    ledger_pack_dir: Path
    output_schema_path: Path


class MulticurrencyReconEnv:
    """Deterministic single-task / dataset environment compatible with verifiers."""

    name: str = "task-g-multicurrency-recon"
    schema_version: str = "1.4"

    def __init__(
        self,
        ledger_pack_dir: str | Path | None = None,
        instruction_path: str | Path | None = None,
    ) -> None:
        self.ledger_pack_dir = (
            Path(ledger_pack_dir) if ledger_pack_dir else DEFAULT_LEDGER_PACK_DIR
        )
        self.instruction_path = (
            Path(instruction_path) if instruction_path else DEFAULT_INSTRUCTION_PATH
        )

    def load_dataset(self) -> list[ReconTaskItem]:
        prompt = (
            self.instruction_path.read_text(encoding="utf-8")
            if self.instruction_path.is_file()
            else "Reconcile /app/ledger_pack/ and write /app/output/reconciliation.json."
        )
        return [
            ReconTaskItem(
                task_id="epistemedeus/multicurrency-ledger-reconciliation",
                prompt=prompt,
                ledger_pack_dir=self.ledger_pack_dir,
                output_schema_path=self.ledger_pack_dir / "output_schema.json",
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
    ledger_pack_dir: str | Path | None = None,
    instruction_path: str | Path | None = None,
    **_kwargs: Any,
) -> MulticurrencyReconEnv:
    """Standard verifiers entry point."""
    return MulticurrencyReconEnv(
        ledger_pack_dir=ledger_pack_dir,
        instruction_path=instruction_path,
    )

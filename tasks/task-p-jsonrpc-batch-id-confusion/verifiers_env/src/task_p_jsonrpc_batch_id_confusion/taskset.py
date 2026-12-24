"""Taskset and load_environment entry point for Task P."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .grader import GradeResult, default_harbor_task_dir, grade_workspace


@dataclass(frozen=True)
class JSONRPCBatchTaskData:
    task_id: str
    prompt: str
    harbor_task_dir: Path
    starter_app_dir: Path
    solution_script: Path


@dataclass(frozen=True)
class JSONRPCBatchTask:
    data: JSONRPCBatchTaskData
    verifier_python: str | None = None

    def score_workspace(self, app_dir: str | Path) -> GradeResult:
        return grade_workspace(
            app_dir=app_dir,
            harbor_task_dir=self.data.harbor_task_dir,
            verifier_python=self.verifier_python,
        )

    def reward(self, app_dir: str | Path) -> float:
        return self.score_workspace(app_dir).reward


@dataclass(frozen=True)
class JSONRPCBatchTasksetConfig:
    harbor_task_dir: Path | None = None
    verifier_python: str | None = None


class JSONRPCBatchTaskset:
    """verifiers-compatible Taskset yielding the JSON-RPC 2.0 batch ID confusion task."""

    def __init__(self, config: JSONRPCBatchTasksetConfig | None = None) -> None:
        self.config = config or JSONRPCBatchTasksetConfig()
        task_dir = (
            Path(self.config.harbor_task_dir).resolve()
            if self.config.harbor_task_dir
            else default_harbor_task_dir()
        )
        prompt = (task_dir / "instruction.md").read_text(encoding="utf-8")
        self._tasks = [
            JSONRPCBatchTask(
                data=JSONRPCBatchTaskData(
                    task_id="epistemedeus/jsonrpc-batch-id-confusion",
                    prompt=prompt,
                    harbor_task_dir=task_dir,
                    starter_app_dir=task_dir / "environment" / "app",
                    solution_script=task_dir / "solution" / "solve.sh",
                ),
                verifier_python=self.config.verifier_python,
            )
        ]

    def __len__(self) -> int:
        return len(self._tasks)

    def __iter__(self) -> Iterator[JSONRPCBatchTask]:
        return iter(self._tasks)

    def __getitem__(self, idx: int) -> JSONRPCBatchTask:
        return self._tasks[idx]


class JSONRPCBatchEnvironment:
    """Minimal verifiers environment wrapper."""

    def __init__(self, taskset: JSONRPCBatchTaskset) -> None:
        self.taskset = taskset

    def score(self, app_dir: str | Path) -> GradeResult:
        return self.taskset[0].score_workspace(app_dir)


def load_environment(
    harbor_task_dir: str | Path | None = None,
    verifier_python: str | Path | None = None,
) -> JSONRPCBatchEnvironment:
    cfg = JSONRPCBatchTasksetConfig(
        harbor_task_dir=Path(harbor_task_dir) if harbor_task_dir else None,
        verifier_python=str(verifier_python) if verifier_python else None,
    )
    return JSONRPCBatchEnvironment(JSONRPCBatchTaskset(cfg))

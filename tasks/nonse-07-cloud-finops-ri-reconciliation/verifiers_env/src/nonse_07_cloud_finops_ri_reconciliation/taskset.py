"""Taskset and load_environment entry point for nonse-07-cloud-finops-ri-reconciliation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .grader import GradeResult, default_harbor_task_dir, grade_workspace


@dataclass(frozen=True)
class CloudFinopsRIReconciliationTaskData:
    task_id: str
    prompt: str
    harbor_task_dir: Path
    starter_app_dir: Path
    solution_script: Path


@dataclass(frozen=True)
class CloudFinopsRIReconciliationTask:
    data: CloudFinopsRIReconciliationTaskData
    verifier_python: str | None = None

    def score_workspace(self, app_dir: str | Path) -> GradeResult:
        return grade_workspace(app_dir, self.data.harbor_task_dir, self.verifier_python)

    def reward(self, app_dir: str | Path) -> float:
        return self.score_workspace(app_dir).reward


class CloudFinopsRIReconciliationTaskset:
    """verifiers-compatible Taskset yielding the cloud FinOps RI reconciliation task."""

    def __init__(self, harbor_task_dir: str | Path | None = None, verifier_python: str | None = None) -> None:
        task_dir = Path(harbor_task_dir).resolve() if harbor_task_dir else default_harbor_task_dir()
        self.verifier_python = verifier_python
        self._tasks = [
            CloudFinopsRIReconciliationTask(
                CloudFinopsRIReconciliationTaskData(
                    task_id="epistemedeus/nonse-07-cloud-finops-ri-reconciliation",
                    prompt=(task_dir / "instruction.md").read_text(encoding="utf-8"),
                    harbor_task_dir=task_dir,
                    starter_app_dir=task_dir / "environment" / "app",
                    solution_script=task_dir / "solution" / "solve.sh",
                ),
                verifier_python=verifier_python,
            )
        ]

    def __len__(self) -> int:
        return len(self._tasks)

    def __iter__(self) -> Iterator[CloudFinopsRIReconciliationTask]:
        return iter(self._tasks)

    def __getitem__(self, idx: int) -> CloudFinopsRIReconciliationTask:
        return self._tasks[idx]


class CloudFinopsRIReconciliationEnvironment:
    """Minimal verifiers environment wrapper."""

    def __init__(self, taskset: CloudFinopsRIReconciliationTaskset) -> None:
        self.taskset = taskset

    def score(self, app_dir: str | Path) -> GradeResult:
        return self.taskset[0].score_workspace(app_dir)


def load_environment(
    harbor_task_dir: str | Path | None = None,
    verifier_python: str | Path | None = None,
) -> CloudFinopsRIReconciliationEnvironment:
    return CloudFinopsRIReconciliationEnvironment(
        CloudFinopsRIReconciliationTaskset(harbor_task_dir, str(verifier_python) if verifier_python else None)
    )

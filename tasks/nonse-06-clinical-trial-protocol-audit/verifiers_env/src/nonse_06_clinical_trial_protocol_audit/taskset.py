"""Taskset and load_environment entry point for nonse-06-clinical-trial-protocol-audit."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .grader import GradeResult, default_harbor_task_dir, grade_workspace


@dataclass(frozen=True)
class ClinicalTrialProtocolAuditTaskData:
    task_id: str
    prompt: str
    harbor_task_dir: Path
    starter_app_dir: Path
    solution_script: Path


@dataclass(frozen=True)
class ClinicalTrialProtocolAuditTask:
    data: ClinicalTrialProtocolAuditTaskData
    verifier_python: str | None = None

    def score_workspace(self, app_dir: str | Path) -> GradeResult:
        return grade_workspace(app_dir, self.data.harbor_task_dir, self.verifier_python)

    def reward(self, app_dir: str | Path) -> float:
        return self.score_workspace(app_dir).reward


class ClinicalTrialProtocolAuditTaskset:
    """verifiers-compatible Taskset yielding the NRM-204 clinical trial protocol audit task."""

    def __init__(self, harbor_task_dir: str | Path | None = None, verifier_python: str | None = None) -> None:
        task_dir = Path(harbor_task_dir).resolve() if harbor_task_dir else default_harbor_task_dir()
        self.verifier_python = verifier_python
        self._tasks = [
            ClinicalTrialProtocolAuditTask(
                ClinicalTrialProtocolAuditTaskData(
                    task_id="epistemedeus/nonse-06-clinical-trial-protocol-audit",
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

    def __iter__(self) -> Iterator[ClinicalTrialProtocolAuditTask]:
        return iter(self._tasks)

    def __getitem__(self, idx: int) -> ClinicalTrialProtocolAuditTask:
        return self._tasks[idx]


class ClinicalTrialProtocolAuditEnvironment:
    """Minimal verifiers environment wrapper."""

    def __init__(self, taskset: ClinicalTrialProtocolAuditTaskset) -> None:
        self.taskset = taskset

    def score(self, app_dir: str | Path) -> GradeResult:
        return self.taskset[0].score_workspace(app_dir)


def load_environment(
    harbor_task_dir: str | Path | None = None,
    verifier_python: str | Path | None = None,
) -> ClinicalTrialProtocolAuditEnvironment:
    return ClinicalTrialProtocolAuditEnvironment(
        ClinicalTrialProtocolAuditTaskset(harbor_task_dir, str(verifier_python) if verifier_python else None)
    )

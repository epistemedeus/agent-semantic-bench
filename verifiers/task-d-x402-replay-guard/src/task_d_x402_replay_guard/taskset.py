"""Taskset and load_environment entry point for Task D (x402 Replay Guard)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .grader import GradeResult, default_harbor_task_dir, grade_workspace


@dataclass(frozen=True)
class X402ReplayGuardTaskData:
    task_id: str
    prompt: str
    harbor_task_dir: Path
    starter_app_dir: Path
    solution_script: Path


@dataclass(frozen=True)
class X402ReplayGuardTask:
    data: X402ReplayGuardTaskData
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
class X402ReplayGuardTasksetConfig:
    harbor_task_dir: Path | None = None
    verifier_python: str | None = None


class X402ReplayGuardTaskset:
    """verifiers v1-compatible Taskset yielding the x402 Replay Guard debugging task."""

    def __init__(self, config: X402ReplayGuardTasksetConfig | None = None) -> None:
        self.config = config or X402ReplayGuardTasksetConfig()

    def load(self) -> Iterator[X402ReplayGuardTask]:
        task_dir = (
            Path(self.config.harbor_task_dir).resolve()
            if self.config.harbor_task_dir
            else default_harbor_task_dir()
        )
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        data = X402ReplayGuardTaskData(
            task_id="epistemedeus/x402-replay-guard-security-debug",
            prompt=instruction,
            harbor_task_dir=task_dir,
            starter_app_dir=task_dir / "environment" / "app",
            solution_script=task_dir / "solution" / "solve.sh",
        )
        yield X402ReplayGuardTask(data=data, verifier_python=self.config.verifier_python)


@dataclass
class X402ReplayGuardEnvironment:
    name: str = "task-d-x402-replay-guard"
    taskset: X402ReplayGuardTaskset = field(default_factory=X402ReplayGuardTaskset)
    verifier_python: str | None = None

    def tasks(self) -> list[X402ReplayGuardTask]:
        return list(self.taskset.load())

    def grade_workspace(self, app_dir: str | Path) -> GradeResult:
        task = self.tasks()[0]
        return task.score_workspace(app_dir)

    def reward_fn(self, app_dir: str | Path) -> float:
        return self.grade_workspace(app_dir).reward


def load_environment(
    harbor_task_dir: str | Path | None = None,
    verifier_python: str | Path | None = None,
) -> X402ReplayGuardEnvironment:
    """verifiers entry point returning the x402 Replay Guard environment."""
    cfg = X402ReplayGuardTasksetConfig(
        harbor_task_dir=Path(harbor_task_dir).resolve() if harbor_task_dir else None,
        verifier_python=os.path.abspath(str(verifier_python)) if verifier_python else None,
    )
    return X402ReplayGuardEnvironment(
        taskset=X402ReplayGuardTaskset(cfg),
        verifier_python=cfg.verifier_python,
    )

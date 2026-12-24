"""Taskset and load_environment entry point for Task A."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .grader import GradeResult, default_harbor_task_dir, grade_workspace


@dataclass(frozen=True)
class OAuthMcpDebugTaskData:
    task_id: str
    prompt: str
    harbor_task_dir: Path
    starter_app_dir: Path
    solution_script: Path


@dataclass(frozen=True)
class OAuthMcpDebugTask:
    data: OAuthMcpDebugTaskData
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
class OAuthMcpDebugTasksetConfig:
    harbor_task_dir: Path | None = None
    verifier_python: str | None = None


class OAuthMcpDebugTaskset:
    """verifiers v1-compatible Taskset yielding the OAuth 2.1 + MCP debugging task."""

    def __init__(self, config: OAuthMcpDebugTasksetConfig | None = None) -> None:
        self.config = config or OAuthMcpDebugTasksetConfig()

    def load(self) -> Iterator[OAuthMcpDebugTask]:
        task_dir = (
            Path(self.config.harbor_task_dir).resolve()
            if self.config.harbor_task_dir
            else default_harbor_task_dir()
        )
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        data = OAuthMcpDebugTaskData(
            task_id="epistemedeus/oauth-mcp-prm-dcr-security-debug",
            prompt=instruction,
            harbor_task_dir=task_dir,
            starter_app_dir=task_dir / "environment" / "app",
            solution_script=task_dir / "solution" / "solve.sh",
        )
        yield OAuthMcpDebugTask(data=data, verifier_python=self.config.verifier_python)


@dataclass
class OAuthMcpDebugEnvironment:
    name: str = "task-a-oauth-mcp-debug"
    taskset: OAuthMcpDebugTaskset = field(default_factory=OAuthMcpDebugTaskset)
    verifier_python: str | None = None

    def tasks(self) -> list[OAuthMcpDebugTask]:
        return list(self.taskset.load())

    def grade_workspace(self, app_dir: str | Path) -> GradeResult:
        task = self.tasks()[0]
        return task.score_workspace(app_dir)

    def reward_fn(self, app_dir: str | Path) -> float:
        return self.grade_workspace(app_dir).reward


def load_environment(
    harbor_task_dir: str | Path | None = None,
    verifier_python: str | Path | None = None,
) -> OAuthMcpDebugEnvironment:
    """verifiers entry point returning the OAuth 2.1 + MCP environment."""
    cfg = OAuthMcpDebugTasksetConfig(
        harbor_task_dir=Path(harbor_task_dir).resolve() if harbor_task_dir else None,
        verifier_python=os.path.abspath(str(verifier_python)) if verifier_python else None,
    )
    return OAuthMcpDebugEnvironment(
        taskset=OAuthMcpDebugTaskset(cfg),
        verifier_python=cfg.verifier_python,
    )

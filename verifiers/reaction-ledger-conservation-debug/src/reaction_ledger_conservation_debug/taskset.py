"""Prime Intellect verifiers v1-style Taskset and v0 load_environment adapter."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tempfile
from typing import Any, Dict, Iterator, List

from .agents import AgentFn
from .fixtures import materialize_workspace
from .grader import GradeResult, grade_workspace

TASK_PROMPT = (
    "Diagnose and repair all 5 coupled defects in reactor_sim/ "
    "(SI unit conversions, reversible stoichiometry and thermal balance conservation, "
    "stiff-step adaptive RK4 integration to exact t_end, deterministic multi-worker "
    "ensemble seeding without config mutation, and SHA-256 checkpoint resume plus "
    "full-precision finite telemetry export)."
)


@dataclass(frozen=True)
class ReactionLedgerTaskData:
    task_id: str
    prompt: str = TASK_PROMPT
    system_prompt: str = (
        "You are a scientific computing engineer debugging a Python chemical kinetics "
        "and thermal-balance simulator. Preserve all physical conservation laws."
    )
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReactionLedgerConfig:
    split: str = "eval"
    timeout_sec: float = 60.0


class ReactionLedgerTask:
    """Single executable coding-and-science task compatible with verifiers v1 conventions."""

    def __init__(self, data: ReactionLedgerTaskData, config: ReactionLedgerConfig) -> None:
        self.data = data
        self.config = config

    def evaluate_agent(self, agent_fn: AgentFn) -> GradeResult:
        with tempfile.TemporaryDirectory(prefix="reaction_ledger_ws_") as td:
            ws = materialize_workspace(Path(td) / "workspace")
            agent_fn(ws)
            return grade_workspace(ws, timeout_sec=self.config.timeout_sec)

    def passed(self, grade: GradeResult) -> bool:
        return grade.passed

    def reward(self, grade: GradeResult) -> float:
        return 1.0 if grade.passed else 0.0


class ReactionLedgerTaskset:
    """verifiers v1-style Taskset implementing load() -> Iterator[ReactionLedgerTask]."""

    def __init__(self, config: ReactionLedgerConfig | None = None) -> None:
        self.config = config or ReactionLedgerConfig()

    def load(self) -> Iterator[ReactionLedgerTask]:
        yield ReactionLedgerTask(
            data=ReactionLedgerTaskData(
                task_id="reaction-ledger-conservation-debug-v1",
                metadata={
                    "category": "scientific-computing",
                    "difficulty": "hard",
                    "coupled_defects": 5,
                },
            ),
            config=self.config,
        )


class ReactionLedgerEnv:
    """verifiers v0-compatible environment wrapper around ReactionLedgerTaskset."""

    def __init__(self, split: str = "eval", timeout_sec: float = 60.0) -> None:
        self.config = ReactionLedgerConfig(split=split, timeout_sec=timeout_sec)
        self.taskset = ReactionLedgerTaskset(self.config)

    def list_tasks(self) -> List[ReactionLedgerTask]:
        return list(self.taskset.load())

    def evaluate(self, agent_fn: AgentFn) -> GradeResult:
        task = self.list_tasks()[0]
        return task.evaluate_agent(agent_fn)

    def grade_workspace(self, workspace_dir: str | Path) -> GradeResult:
        return grade_workspace(workspace_dir, timeout_sec=self.config.timeout_sec)


def load_environment(split: str = "eval", timeout_sec: float = 60.0, **_: Any) -> ReactionLedgerEnv:
    """Prime Intellect verifiers v0 entry point."""
    return ReactionLedgerEnv(split=split, timeout_sec=timeout_sec)

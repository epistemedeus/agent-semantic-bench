"""verifiers-compatible environment for Task H (Zero-Downtime Migration)."""

from .grader import GradeResult, grade_workspace
from .taskset import (
    ZeroDowntimeMigrationEnvironment,
    ZeroDowntimeMigrationTask,
    ZeroDowntimeMigrationTaskData,
    ZeroDowntimeMigrationTaskset,
    ZeroDowntimeMigrationTasksetConfig,
    load_environment,
)

__all__ = [
    "GradeResult",
    "ZeroDowntimeMigrationEnvironment",
    "ZeroDowntimeMigrationTask",
    "ZeroDowntimeMigrationTaskData",
    "ZeroDowntimeMigrationTaskset",
    "ZeroDowntimeMigrationTasksetConfig",
    "grade_workspace",
    "load_environment",
]

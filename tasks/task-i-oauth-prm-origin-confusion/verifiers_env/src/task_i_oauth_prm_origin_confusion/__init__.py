"""verifiers-compatible environment for Task I (OAuth PRM Origin Confusion MCP)."""

from .grader import GradeResult, grade_workspace
from .taskset import (
    OAuthPRMOriginEnvironment,
    OAuthPRMOriginTask,
    OAuthPRMOriginTaskData,
    OAuthPRMOriginTaskset,
    OAuthPRMOriginTasksetConfig,
    load_environment,
)

__all__ = [
    "GradeResult",
    "OAuthPRMOriginEnvironment",
    "OAuthPRMOriginTask",
    "OAuthPRMOriginTaskData",
    "OAuthPRMOriginTaskset",
    "OAuthPRMOriginTasksetConfig",
    "grade_workspace",
    "load_environment",
]

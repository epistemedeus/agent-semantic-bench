"""verifiers-compatible environment for Task A (OAuth 2.1 PRM/DCR + MCP)."""

from .grader import GradeResult, grade_workspace
from .taskset import (
    OAuthMcpDebugEnvironment,
    OAuthMcpDebugTask,
    OAuthMcpDebugTaskData,
    OAuthMcpDebugTaskset,
    OAuthMcpDebugTasksetConfig,
    load_environment,
)

__all__ = [
    "GradeResult",
    "OAuthMcpDebugEnvironment",
    "OAuthMcpDebugTask",
    "OAuthMcpDebugTaskData",
    "OAuthMcpDebugTaskset",
    "OAuthMcpDebugTasksetConfig",
    "grade_workspace",
    "load_environment",
]

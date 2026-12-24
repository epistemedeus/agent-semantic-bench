# task-a-oauth-mcp-debug (verifiers environment)

Deterministic RL verifier environment wrapping the Harbor 1.4 OAuth 2.1 PRM/DCR + MCP security debugging task.

## Security Boundary
The grader invokes `harbor_task/tests/test.sh` in a completely isolated subprocess with scrubbed Python environment variables (`-I`, `PYTHONNOUSERSITE=1`, `--noconftest`) and NEVER exports candidate `APP_DIR` into the verifier `PYTHONPATH`. All candidate behavior is exercised over raw HTTP and JSON-RPC 2.0 on an ephemeral loopback port.

## Entry Points
- `load_environment(harbor_task_dir=None, verifier_python=None)`: returns an `OAuthMcpDebugEnvironment` with `taskset`, `grade_workspace`, and `reward_fn`.
- `OAuthMcpDebugTaskset`: v1-style taskset yielding `OAuthMcpDebugTask` instances with prompt, rubric metadata, and deterministic reward scoring.

# task-e-api-breaking-diff (verifiers environment)

Deterministic `verifiers`-compatible environment for evaluating agentic OpenAPI 3.1, MCP `tools/list`, changelog, and client-usage migration impact analysis.

## Entry Point
- `verifiers.environments`: `task-e-api-breaking-diff = "task_e_api_breaking_diff:load_environment"`

## Reward
Binary `1.0` iff all 8 breaking changes (including silent semantic breaks), all 3 benign non-breaking decoys, all affected-client mappings, severities, source documents, and summary counts match exact ground truth; otherwise `0.0`.

# task-f-mcp-tool-poisoning (verifiers_env)

Isolated `verifiers`-compatible environment wrapper for Harbor 1.4 Task F (`epistemedeus/mcp-tool-poisoning-guard-debug`).

## Usage

```python
from task_f_mcp_tool_poisoning import load_environment

env = load_environment()
result = env.score("/path/to/candidate/app")
print(result.reward, result.passed)
```

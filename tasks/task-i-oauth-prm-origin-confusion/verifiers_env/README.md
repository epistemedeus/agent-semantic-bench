# task-i-oauth-prm-origin-confusion (verifiers_env)

Isolated `verifiers` wrapper around `../harbor_task/tests/test.sh`.

## Usage

```python
from task_i_oauth_prm_origin_confusion import load_environment

env = load_environment()
result = env.score("/path/to/candidate/app")
print(result.reward, result.passed)
```

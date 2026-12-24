# task-q-oauth-pkce-s256-downgrade (verifiers_env)

Isolated `verifiers` wrapper around `../harbor_task/tests/test.sh`.

## Usage

```python
from task_q_oauth_pkce_s256_downgrade import load_environment

env = load_environment()
result = env.score("/path/to/candidate/app")
print(result.reward, result.passed)
```

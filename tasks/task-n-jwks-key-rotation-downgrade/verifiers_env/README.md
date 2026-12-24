# verifiers Environment: Task N (Ed25519 JWKS Key Rotation Downgrade)

Provides a `verifiers`-compatible `load_environment()` wrapper around the isolated Harbor 1.4 grader (`harbor_task/tests/test.sh`).

## Usage

```python
from task_n_jwks_key_rotation_downgrade import load_environment

env = load_environment()
task = env.tasks()[0]
result = env.grade_workspace("/path/to/candidate/app")
print(result.reward, result.passed)
```

# task-m-stripe-idempotency-currency-bug (verifiers environment)

Isolated black-box `verifiers` environment wrapping Harbor 1.4 Task M (`epistemedeus/stripe-idempotency-currency-bug-debug`).

## Usage

```python
from task_m_stripe_idempotency_currency_bug import load_environment

env = load_environment()
result = env.score("/path/to/candidate/app")
print(result.reward, result.passed)
```

## Tests

```bash
PYTHONPATH=src pytest -v tests/test_env.py
```

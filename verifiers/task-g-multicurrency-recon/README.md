# task-g-multicurrency-recon (verifiers_env)

Deterministic `verifiers`-compatible environment for **Task G: Multi-Rail Ledger Reconciliation** (Vespera Digital Commerce LLC, November 2026).

## Usage

```python
from task_g_multicurrency_recon import load_environment

env = load_environment()
dataset = env.load_dataset()
score = env.reward_fn(completion_json_text)
```

## Scoring Contract

- `1.0`: Exact schema compliance, `blended_total_forbidden = true`, exact integer minor-unit and fixed-precision decimal strings across `USD`, `USDC`, and `OUSD`, exact webhook deduplication sets, and exact sorted discrepancies.
- `0.0`: Any missing field, currency mixing, off-by-one rounding error, double-counted webhook, missed Nov 30 webhook, missed dispute fee retention, or misclassified discrepancy.

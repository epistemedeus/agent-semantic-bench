# task-b-crossborder-entity (verifiers environment)

> **Benchmark Notice:** 100% synthetic benchmark dataset for compliance reasoning; not legal or tax advice.

This package wraps the Harbor 1.4 non-SWE compliance reasoning task (`epistemedeus/crossborder-entity-compliance-reasoning`) in a `verifiers`-compatible Python package exposing `load_environment(...)` and deterministic pure-data reward scoring (`grade_assessment`, `grade_file`).

## Anti-Reward-Hacking Design

- Grading reads candidate output strictly as pure JSON data (`json.loads`) and never imports or executes code from the candidate workspace.
- Strict all-or-nothing reward: returns `1.0` only when schema, ordering, exact per-case classifications, Form 5472 counts, integer USD-cent reportable totals, statutory penalty exposure, IRC 7503 due dates, merchant payout eligibility, sorted reason codes, required citations, and portfolio totals all match exact ground truth; otherwise `0.0`.

## Running Tests

```bash
PYTHONPATH=src pytest -v tests/test_env.py
```

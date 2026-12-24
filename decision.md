# Plan 40 Wave 2 Merge Decision Record: agent-semantic-bench

Timestamp: 2026-12-24 01:05:58 PST
Workspace: `/workspace/plan40-20261224/02-eval-suite-public/agent-semantic-bench/`
Status: COMPLETE AND LOCALLY VERIFIED (10/10 tasks merged; ready for `gh repo create epistemedeus/agent-semantic-bench --public`; zero external writes executed).

## Tasks Integrated (10/10)

All 10 verified Harbor 1.4 (`schema_version = "1.4"`, `environment_mode = "separate"`) tasks and Prime Intellect `verifiers` packages are merged from read-only Plan 39B and Plan 40 sources:

1. `http200-semantic-integrity` (from `plan39/02-rl-env-bounty/w2-env1-http200-integrity/`)
2. `reaction-ledger-conservation-debug` (from `plan39/02-rl-env-bounty/w3-env2-bounty-match/`)
3. `task-a-oauth-mcp-debug` (from `plan39/06-datavendor-tasks/task-a-oauth-mcp-debug/`)
4. `task-b-crossborder-entity` (from `plan39/06-datavendor-tasks/task-b-crossborder-entity/`)
5. `task-c-stripe-webhook-money` (from `plan40/06-datavendor-wave2/task-c-stripe-webhook-money/`)
6. `task-d-x402-replay-guard` (from `plan40/06-datavendor-wave2/task-d-x402-replay-guard/`)
7. `task-e-api-breaking-diff` (from `plan40/06-datavendor-wave2/task-e-api-breaking-diff/`)
8. `task-f-mcp-tool-poisoning` (from `plan40/w2-datavendor-wave3/task-f-mcp-tool-poisoning/`)
9. `task-g-multicurrency-recon` (from `plan40/w2-datavendor-wave3/task-g-multicurrency-recon/`)
10. `task-h-zero-downtime-migration` (from `plan40/w2-datavendor-wave3/task-h-zero-downtime-migration/`)

## Verification Evidence (`bench-report.txt`)

- Built 10 pure-Python wheels into `wheelhouse/` and installed all 10 into a fresh isolated venv.
- `pytest -v --import-mode=importlib -p no:cacheprovider` across all 10 `verifiers/*/tests` suites + `tests/test_repo_smoke.py`: **60 passed, 0 failed, 0 skipped** (232.57s), including tamper/symlink regression suites, plain-checkout `env -i PATH=/usr/bin:/bin HOME=/tmp` execution, scoreboard, sample naive/oracle submissions, and automated 0 em/en dash check.
- `run_bench.py --mode scoreboard`: **Naive 0.0000 (0/10) vs Oracle 1.0000 (10/10)** (every task 0.0 naive vs 1.0 oracle).
- `run_bench.py --mode naive --assert-max-score 0.0`: **0.0000 (0/10 PASS)**.
- `run_bench.py --mode oracle --assert-min-score 1.0`: **1.0000 (10/10 PASS)**.

## Hygiene and Boundaries

- Zero em dashes (U+2014) or en dashes (U+2013) across all authored files.
- Zero `dist/`, `build/`, `out/`, `coverage/`, `target/`, or `.git/` directories.
- `/workspace/plan39-20261224/`, `/workspace/plan40-20261224/06-datavendor-wave2/`, and `/workspace/plan40-20261224/w2-datavendor-wave3/` remained strictly read-only.
- No external commands executed (`gh repo create`, `git push`, PRs, posts, or emails).

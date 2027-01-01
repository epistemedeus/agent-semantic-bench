# agent-semantic-bench

Deterministic, anti-reward-hacking RL and evaluation benchmark suite of 10 tasks covering HTTP-200 silent semantic failures, coupled scientific conservation bugs, OAuth 2.1 + MCP security defects, cross-border US entity compliance, Stripe webhook HMAC and multi-currency ledger races, HTTP 402 x402 replay protection, OpenAPI/MCP semantic breaking-change diffs, MCP tool-poisoning defense, multi-rail USD/USDC/OUSD ledger reconciliation, and zero-downtime SQLite schema migrations. Ships in both Harbor 1.4 (`tasks/`) and Prime Intellect `verifiers` (`verifiers/`) formats.

## Quickstart

```bash
python3 -m venv .venv && .venv/bin/pip install pytest wheelhouse/*.whl
.venv/bin/python run_bench.py --mode scoreboard
.venv/bin/python run_bench.py --submissions examples/sample_oracle_submission.json --assert-min-score 1.0
```

[Try a CAD handoff](examples/cad-receiving/README.md) and see whether your agent releases a corrected part exactly once. This example scores 19 events separately.

[Choose the dimension](examples/edge-length/README.md) for a 13 mm edge. Read the DXF and the actual LibreCAD print to distinguish width from length.

[Reopen a linked checkout](examples/linked-quote/README.md) with two different accepted prices. Six replays show which amount the buyer sees on returning.

[Which invoice changed?](examples/receipt-revision/README.md) Nine units accepted and $300 paid in both cases. One corrected receipt can put $50 on a different invoice.

[Check a September time report after an October entry](examples/worklog-cut/README.md). Two rows and one hour survive, but the wrong client gets both half-hours.

[Find the job both Exchange reports missed](examples/ews-usage/README.md). Two application IDs and 21 calls in each export. Who needs a follow-up? Bring the runbook before comparing the totals.

[Replay a Shopify return with the tags removed](examples/shopify-ask-return/README.md). Two renderers get a successful answer. One drops the condition and the other cites the product instead of the policy.

[Check a Shopify widget before its old loader goes away](examples/script-tag-handoff/README.md). The app reports an active embed and one offer is visible. Can your agent tell which loader put it there?

[Check the actual cart line](examples/cart-stamp/README.md). A shopper selects Clay and enters LYN. Can your agent catch a stamped Moss journal behind the same confirmation?

[Check two engravings on one Shopify variant](skills/shopify-cart-lines/SKILL.md) · [中文示例](skills/shopify-cart-lines/references/inputs.md). The shopper wants one LYN journal and one 玥 journal. The cart says two. Run the local check to see which engraving went missing, then replay the same shopping list after a fix. Python 3.10+, no store connection.

[Try the browser example](https://tradeoff.epistemedeus.workers.dev/shopify-cart#order-check) to trace a different mistake back to the Add to Cart button.

[Test a subscription pause](examples/pause-window/README.md). Four handlers finish at active revision 101. Which ones missed the pause at the packing cutoff?

[Try a first-renewal check](examples/first-renewal/README.md) where a one-time gift hides a missing refill. Edit two cells and see the result change while the order count stays the same.

[Find the one changed order](examples/settlement-pair/README.md) in two $39.99 deposits. Swap the source and saved files to see whether an agent can distinguish a real loss from a misassigned fee.

[Compare two €69.49 invoices](examples/invoice-breakdown/README.md) that pass the same checks. Find which tax amounts disagree with the order, then verify a two-line correction.

[Run the standalone Appstle example](examples/recovery-report/README.md) to see which December recovery counts a Shopify agent should keep when reports arrive out of order.

[Check a robot’s camera against its actions](examples/robot-camera/README.md). A controlled swap preserved every timestamp and row count. A source-order check found all 16,798 misplaced frames.

[Which sensor reading was reused?](examples/held-sample/README.md) Three different MCAPs yield the same five files. Recover the difference with a tagged second reading.

[Find a missed edit](examples/changed-rows/README.md) when a factory export has every lot or a subscription search omits a cancellation. Compare two successful syncs with different outcomes at the source.

## Benchmark Scoreboard

Every task uses an isolated Harbor 1.4 verifier (`schema_version = "1.4"`, `environment_mode = "separate"`) that scrubs Python environment variables, rejects symlink escapes and interpreters inside `APP_DIR`, runs `python -I -m pytest -c /dev/null --noconftest` from a private temp directory, and cross-checks private JUnit XML with `python -I -S`.

| Task | Domain | Format | Naive Agent | Rigorous / Oracle Agent |
| --- | --- | --- | ---: | ---: |
| `http200-semantic-integrity` | HTTP-200 silent semantic failure across entity IDs, units (USD, USDC, XNO, sats), schema/pagination, and payment quotes | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `reaction-ledger-conservation-debug` | 5 coupled chemical kinetics, SI unit, stiff ODE, ensemble RNG, and checkpoint/telemetry conservation defects | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-a-oauth-mcp-debug` | 4 coupled OAuth 2.1 PRM/DCR and MCP `readOnlyHint` security defects verified over raw HTTP + JSON-RPC 2.0 | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-b-crossborder-entity` | Cross-border US entity compliance (Form 5472, Form 8832 75-day rule, IRC 7503 shifts, FX/unit normalization, payout gates) | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-c-stripe-webhook-money` | 4 coupled Stripe webhook HMAC/replay, concurrent idempotency, multi-currency minor-unit (USD/JPY/USDC), and dispute/refund ledger defects | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-d-x402-replay-guard` | 5 coupled HTTP 402 x402 stale quote, cross-endpoint/concurrent receipt replay, URL canonicalization, payee binding, and atomic USDC unit defects | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-e-api-breaking-diff` | Multi-document OpenAPI 3.1 + MCP `tools/list` + changelog semantic breaking-change diff (8 breaking changes, 3 additive decoys, client impact) | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-f-mcp-tool-poisoning` | MCP tool-poisoning defense (invisible Unicode smuggling, homoglyph confusables, prompt-injection sanitization, schema/annotation guards) | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-g-multicurrency-recon` | Multi-rail USD (Stripe), USDC (Base), and OUSD (Tempo) ledger and webhook reconciliation with strict asset separation | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| `task-h-zero-downtime-migration` | Zero-downtime SQLite WAL expand/backfill/cutover migration state machine with dual-write consistency and rollback safety | Harbor 1.4 + `verifiers` | 0.0 | 1.0 |
| **Suite Mean** | **10 deterministic tasks** | **Harbor 1.4 + `verifiers`** | **0.0000** | **1.0000** |

## Evaluate Your Own Agent

Pass any external agent submission JSON to `run_bench.py` to grade it against the real hidden verifiers:

```bash
.venv/bin/python run_bench.py --submissions examples/sample_naive_submission.json --assert-max-score 0.0
.venv/bin/python run_bench.py --submissions examples/sample_oracle_submission.json --assert-min-score 1.0
.venv/bin/python run_bench.py --submissions my_agent.json --tasks task-f-mcp-tool-poisoning,task-g-multicurrency-recon --json-out report.json
```

Submission JSON format (`{"tasks": {...}}`):

- `http200-semantic-integrity`: `{"report": {"episodes": {...}}}` (`audit_report.json` schema).
- Code workspace tasks (`reaction-ledger-conservation-debug`, `task-a-oauth-mcp-debug`, `task-c-stripe-webhook-money`, `task-d-x402-replay-guard`, `task-f-mcp-tool-poisoning`, `task-h-zero-downtime-migration`): `{"files": {"<relative_path>": "<file_contents>"}}` (path traversal rejected).
- `task-b-crossborder-entity`: `{"assessment": {"schema_version": "1.0", "cases": [...]}}` (`output/assessment.json` schema).
- `task-e-api-breaking-diff`: `{"migration_impact": {...}}` (`output/migration_impact.json` schema).
- `task-g-multicurrency-recon`: `{"reconciliation": {...}}` (`output/reconciliation.json` schema).

## Prime Intellect `verifiers` Wheels

Pre-built pure-Python wheels live in `wheelhouse/` and can be rebuilt from `verifiers/`:

```bash
for pkg in verifiers/*; do
  python3 -m build --wheel --no-isolation --outdir wheelhouse "$pkg"
done
```

Each package exposes a `verifiers.environments` entry point (`load_environment`) with zero runtime third-party dependencies (Python 3.11+ stdlib only).

## Related Tools and Custom Evals

- Open-source MCP OAuth and metadata conformance checker: [epistemedeus/mcp-store-gate](https://github.com/epistemedeus/mcp-store-gate)
- [SameDayDesk first-use report](https://samedaydesk.com/first-use-report) for one task on your public tool.

## License

MIT License. See `LICENSE`. The standalone [Shopify cart skill](skills/shopify-cart-lines/LICENSE.txt) uses MIT-0.

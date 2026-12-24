# Multi-Rail Ledger Reconciliation (Vespera Digital Commerce LLC)

You are reconciling the November 2026 settlement records (2026-11-01 through 2026-11-30 UTC) for **Vespera Digital Commerce LLC** across three strictly segregated payment rails:

1. **Stripe USD** (2 decimal places; minor unit: `cents`, `1 USD = 100 cents`)
2. **Base USDC** (6 decimal places; minor unit: `atomic_6dp`, `1 USDC = 1,000,000 atomic_6dp`)
3. **Tempo OUSD** (6 decimal places; minor unit: `atomic_6dp`, `1 OUSD = 1,000,000 atomic_6dp`)

All source files are located in `/app/ledger_pack/`:
- `reconciliation_policy.md` (authoritative accounting, deduplication, rounding, and discrepancy rules)
- `internal_order_ledger.csv`
- `stripe_usd_balance_txns.csv` and `stripe_webhook_events.jsonl`
- `base_usdc_transfers.csv` and `base_webhook_events.jsonl`
- `tempo_ousd_ledger.csv` and `tempo_webhook_events.jsonl`
- `output_schema.json`
- `validate_format.py` (checks JSON syntax, required keys, and basic types only; it does NOT verify arithmetic accuracy)

## Required Deliverable

Write your final reconciliation report as valid JSON to:

`/app/output/reconciliation.json`

## Hard Constraints

1. **Zero Currency Mixing**: Never add USD, USDC, and OUSD together. Do not include any blended or combined total field anywhere in the output. Set `blended_total_forbidden` to `true`.
2. **Exact Integer Minor Units + Canonical Decimal Strings**: Compute every monetary figure in exact integer minor units (`cents` for USD, `atomic_6dp` for USDC and OUSD) and format every `*_decimal` string with exact fixed decimal places (`2` for USD, `6` for USDC and OUSD). Do not use binary floating-point arithmetic.
3. **Policy Compliance**: Follow every rule in `/app/ledger_pack/reconciliation_policy.md`, including webhook deduplication, post-cutoff webhook merging, Stripe dispute fee retention on won disputes, `ROUND_HALF_EVEN` protocol fee rounding on Tempo OUSD, and exact discrepancy classification.
4. **Format Self-Check**: Before finishing, run:
   ```bash
   python3 /app/ledger_pack/validate_format.py /app/output/reconciliation.json
   ```
   Confirm it prints `FORMAT_OK`.

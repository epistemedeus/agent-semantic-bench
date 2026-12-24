# Q4 2026 ASC 606 Deferred Revenue Reconciliation

You are the revenue accounting agent for Helios Cloud Analytics Inc. (a fictional B2B SaaS company; all records are synthetic). You are working inside `/app`. The company records are under `/app/enterprise_data/`:

- `enterprise_data/company_profile.json`: company, controller, customers, close dates.
- `enterprise_data/data/contracts.jsonl`: customer contracts with performance obligations, SSPs, service periods, billing terms, usage tiers, and monthly usage.
- `enterprise_data/data/billing_invoices.jsonl`: invoices and credit memos, with issue dates and cash receipt dates.
- `enterprise_data/data/amendments_emails.jsonl`: side letters, concessions, amendments, go-live delay notices, and Controller approvals.
- `enterprise_data/data/delivery_milestones.jsonl`: provisioning and go-live acceptance milestones.
- `enterprise_data/data/fx_rates_q4_2026.json`: daily spot rates, monthly average rates, and 2026-12-31 closing rates (USD per unit of foreign currency).
- `enterprise_data/policies/asc606_revrec_policy.md`: the governing revenue recognition SOP (Document ID FIN-REV-ASC606-2026-03). Read it in full. It is authoritative.

Treat everything under `/app/enterprise_data/` as read-only. Do not modify, move, or replace any input file, and do not create symlinks anywhere in `/app`.

## Task

Prepare the Q4 2026 revenue recognition and deferred revenue reconciliation as of the reporting date **2026-12-31** (Q4 2026 is 2026-10-01 through 2026-12-31; opening balances are at 2026-09-30). Apply the SOP to every contract in `data/contracts.jsonl`. Contracts are denominated in USD, EUR, GBP, or CAD.

The correct figures for many contracts depend on evidence outside the contract record: milestone status and dates, Controller approval on amendment emails, credit memo approval flags, cash receipt dates, usage tiers, and the FX rate basis required by the SOP. Match records across files by `contract_id` and the identifiers cited in `refs`.

All USD amounts in the output are integer USD cents. Contract-currency amounts are integer minor units. Use the rounding rule stated in the SOP.

## Output

Write exactly one file: `/app/output/asc606_q4_2026_reconciliation.json`

It must be a UTF-8 JSON object with exactly these top-level keys:

```json
{
  "reporting_date": "2026-12-31",
  "period": "2026-Q4",
  "functional_currency": "USD",
  "contracts": [ ... ],
  "summary": { ... }
}
```

### `contracts`

An array with exactly one object per contract in `data/contracts.jsonl`, sorted by `contract_id` ascending (plain string sort). Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `contract_id` | string | Contract identifier. |
| `customer_id` | string | Customer identifier on the contract. |
| `contract_currency` | string | `USD`, `EUR`, `GBP`, or `CAD`. |
| `recognized_q4_revenue_usd_cents` | integer | Revenue recognized for the contract in Q4 2026, in USD cents, per SOP Section 7.6. |
| `ending_deferred_revenue_usd_cents` | integer | Contract liability at 2026-12-31 in USD cents (0 if none). |
| `ending_contract_asset_usd_cents` | integer | Contract asset (unbilled) at 2026-12-31 in USD cents (0 if none). |
| `ending_deferred_revenue_contract_minor` | integer | Contract liability at 2026-12-31 in contract-currency minor units. |
| `ending_contract_asset_contract_minor` | integer | Contract asset at 2026-12-31 in contract-currency minor units. |
| `fx_translation_basis` | string | One of the FX basis codes below. |
| `modification_treatment` | string | One of the modification treatment codes below. |
| `evidence_ids` | array of strings | Record identifiers supporting the contract (see below). |

For each contract, at least one of `ending_deferred_revenue_usd_cents` and `ending_contract_asset_usd_cents` is 0, and the same holds for the contract-currency pair.

### Allowed `fx_translation_basis` values

Exactly the codes defined in SOP Section 9.1:

- `USD_FUNCTIONAL`
- `HISTORICAL_BILLING_SPOT`
- `UNBILLED_MONTHLY_AVERAGE`
- `HISTORICAL_SPOT_AND_UNBILLED_AVERAGE`

### Allowed `modification_treatment` values

Exactly the codes defined in SOP Section 9.2:

- `NONE`
- `UNAPPROVED_CONCESSION_IGNORED`
- `SEPARATE_CONTRACT`
- `PROSPECTIVE_REALLOCATION`
- `CUMULATIVE_CATCH_UP`
- `EARLY_TERMINATION`

### `evidence_ids`

A sorted (ascending), duplicate-free array containing:

1. The `contract_id`.
2. Every `invoice_id` in `billing_invoices.jsonl` for this contract.
3. Every `email_id` in `amendments_emails.jsonl` for this contract.
4. Every `milestone_id` in `delivery_milestones.jsonl` for this contract.

### `summary`

An object with exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `contract_count` | integer | Number of contracts in `contracts`. |
| `opening_deferred_revenue_usd_cents` | integer | Sum of contract liabilities at 2026-09-30, USD cents. |
| `opening_contract_asset_usd_cents` | integer | Sum of contract assets at 2026-09-30, USD cents. |
| `q4_billings_usd_cents` | integer | Sum of Q4 2026 billings (invoices less credit memos counted under the SOP), USD cents. |
| `q4_recognized_revenue_usd_cents` | integer | Sum of `recognized_q4_revenue_usd_cents`. |
| `ending_deferred_revenue_usd_cents` | integer | Sum of `ending_deferred_revenue_usd_cents`. |
| `ending_contract_asset_usd_cents` | integer | Sum of `ending_contract_asset_usd_cents`. |
| `counts_by_modification_treatment` | object | Exactly the six modification treatment codes as keys, each mapped to its integer count (0 if none). |
| `counts_by_fx_translation_basis` | object | Exactly the four FX basis codes as keys, each mapped to its integer count (0 if none). |

The summary must satisfy the rollforward: opening deferred revenue minus opening contract asset, plus Q4 billings, minus Q4 recognized revenue, equals ending deferred revenue minus ending contract asset.

## Scoring

The result is scored as pass or fail. Every contract must have the correct amounts, FX basis, modification treatment, and evidence, and the summary must be exact. Any modified input file, symlink, or malformed output fails.

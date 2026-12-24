# Cloud FinOps Commitment Reconciliation, November 2026

You are the Cloud FinOps analyst for Stratos Data Systems Inc. (a fictional company; all records are synthetic). You are working inside `/app`. The company records are under `/app/enterprise_data/`:

- `enterprise_data/company_profile.json`: company, cost centers, reconciliation period.
- `enterprise_data/data/commitments.jsonl`: 14 commitments (AWS Regional and Zonal Reserved Instances, one convertible RI, an AWS Compute Savings Plan, GCP resource-based and spend-based CUDs).
- `enterprise_data/data/hourly_usage_summary.jsonl`: November 2026 usage rows per UTC day, cost center, region, zone, family, size, operating system, and tenancy, with on-demand and commitment rates.
- `enterprise_data/data/cloud_invoices.jsonl`: AWS and GCP November 2026 invoice lines.
- `enterprise_data/data/finops_emails.jsonl` and `enterprise_data/data/chat_finops.jsonl`: FinOps correspondence.
- `enterprise_data/policies/finops_reconciliation_sop.md`: the governing SOP (Document ID FIN-CLOUD-RECON-2026-11). Read it in full. It is authoritative.

Treat everything under `/app/enterprise_data/` as read-only. Do not modify, move, or replace any input file, and do not create symlinks anywhere in `/app`.

## Task

Reconcile every commitment for November 2026 (30 days, 720 hours) against actual usage, compute cost-center chargebacks, and identify invoice overcharges and credits due, following the SOP. Some rules and facts live outside the data tables: commitment exchanges, sharing priority, the waste chargeback rule, tenancy and operating system restrictions, and credit memos appear in email and chat. Match records across channels using their identifiers.

All money in the output is integer USD cents. Use the rounding rule stated in the SOP.

## Output

Write exactly one file: `/app/output/finops_nov_2026_reconciliation.json`

It must be a UTF-8 JSON object with exactly these top-level keys:

```json
{
  "period": "2026-11",
  "commitments": [ ... ],
  "cost_centers": [ ... ],
  "invoice_adjustments": [ ... ],
  "summary": { ... }
}
```

### `commitments`

An array with exactly one object per commitment in `commitments.jsonl`, sorted by `commitment_id` ascending. Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `commitment_id` | string | Commitment identifier. |
| `provider` | string | `AWS` or `GCP`. |
| `commitment_type` | string | `commitment_type` as recorded for the commitment. |
| `owning_cost_center` | string | Owning cost center as recorded. |
| `commitment_cost_usd_cents` | integer | Amortized commitment cost for November 2026. |
| `utilized_commitment_usd_cents` | integer | Portion of the commitment cost consumed by eligible usage. |
| `unused_waste_usd_cents` | integer | `commitment_cost_usd_cents` minus `utilized_commitment_usd_cents`. |
| `utilization_bps` | integer | Utilization in basis points (10000 = 100 percent), as defined by the SOP. |
| `evidence_ids` | array of strings | Record identifiers supporting the result, sorted ascending, unique. |

### `cost_centers`

An array with exactly one object per cost center, in the order `CC-CORE`, `CC-ML`, `CC-DATA`, `CC-EDGE`, `CC-SEC`, `CC-SANDBOX`. Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `cost_center` | string | Cost center identifier. |
| `commitment_covered_usd_cents` | integer | Share of utilized commitment cost for usage consumed by this cost center. |
| `on_demand_usd_cents` | integer | On-demand cost of this cost center's usage not covered by any commitment. |
| `unused_commitment_waste_usd_cents` | integer | Unused commitment waste charged to this cost center under the SOP. |
| `marketplace_usd_cents` | integer | AWS Marketplace charges billed to this cost center. |
| `edp_discount_usd_cents` | integer | EDP discount credited to this cost center. |
| `net_chargeback_usd_cents` | integer | Net chargeback as defined by the SOP. |
| `evidence_ids` | array of strings | Sorted ascending, unique. |

### `invoice_adjustments`

An array of invoice disputes and credits due, sorted by `adjustment_id` ascending. Assign IDs `ADJ-01`, `ADJ-02`, ... in provider order (AWS then GCP), with duplicate charges before EDP discrepancies within AWS. Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `adjustment_id` | string | `ADJ-01`, `ADJ-02`, ... |
| `provider` | string | `AWS` or `GCP`. |
| `adjustment_type` | string | One of `DUPLICATE_CHARGE`, `UNAPPLIED_CREDIT_MEMO`, `EDP_BASE_ERROR`. |
| `amount_usd_cents` | integer | Positive amount of the overcharge or credit due. |
| `evidence_ids` | array of strings | Sorted ascending, unique. |

Include only adjustments that the records support.

### `summary`

An object with exactly these keys, all integers:

| Key | Meaning |
|---|---|
| `commitment_count` | Number of commitments. |
| `cost_center_count` | Number of cost centers. |
| `total_commitment_cost_usd_cents` | Sum of commitment costs. |
| `total_utilized_commitment_usd_cents` | Sum of utilized commitment costs. |
| `total_unused_waste_usd_cents` | Sum of unused waste. |
| `total_net_chargeback_usd_cents` | Sum of net chargebacks. |
| `total_marketplace_usd_cents` | Sum of Marketplace charges. |
| `total_edp_discount_usd_cents` | Sum of cost-center EDP discounts. |
| `total_invoice_adjustment_usd_cents` | Sum of invoice adjustment amounts. |
| `org_utilization_bps` | Round half even of total utilized commitment cost x 10000 / total commitment cost. |

### Evidence identifiers

Use sorted, unique identifiers for each row. Cite only the records specified below. Usage rows are calculation inputs and are omitted from the evidence lists.

- For a commitment cite its ID and the SOP document ID. For shared commitments include the Controller’s sharing-priority email. Include the TAM confirmation for an exchange and the analyst’s relevant answer for zonal size restrictions, the Windows RI, and the regional RI affected by dedicated tenancy. The corresponding chat question or exchange confirmation is optional.
- For a cost center cite the SOP, sharing-priority and EDP renewal emails, its Marketplace lines, and the TAM confirmation if it owns the exchanged RI. Related tenancy, Windows or exchange chat for that cost center is optional.
- For a duplicate cite both lines and the support dispute email. For an EDP discrepancy cite the EDP credit line and renewal email. The first-party lines and support dispute email may also be cited. For the missing SLA credit cite the credit memo email and invoice credit line.

## Evaluation

The verifier checks the schema, every commitment, every cost center, the invoice adjustments, the summary, the evidence identifiers, and that all input files are unchanged. The reward is 1.0 only if every check passes, otherwise 0.0.

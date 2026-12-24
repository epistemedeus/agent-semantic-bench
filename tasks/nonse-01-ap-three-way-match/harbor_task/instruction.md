# AP Batch Reconciliation, Payment Run 2026-11-05

You are the Accounts Payable operations agent for Meridian Industrial Supply Co. (a fictional company; all records are synthetic). You are working inside `/app`. The company records are under `/app/meridian_data/`:

- `meridian_data/company_profile.json`: company, org chart, key dates.
- `meridian_data/data/*.jsonl`: `ap_ar_ledger`, `purchase_orders`, `receiving_logs`, `emails`, `chat_messages`, `vendor_registry`, `crm_pipeline`, `support_tickets`.
- `meridian_data/policies/ap_three_way_match_sop.md`: the governing SOP (Document ID FIN-AP-3WM-2026-04). Read it in full. It is authoritative.
- `meridian_data/policies/fx_rates_oct_nov_2026.json`: daily FX reference rates.

Treat everything under `/app/meridian_data/` as read-only. Do not modify, move, or replace any input file, and do not create symlinks anywhere in `/app`.

## Task

Prepare the AP batch for the payment run whose batch review date is **2026-11-05**. Apply the SOP to every vendor invoice (`ledger_type` = `AP_INVOICE`) in `data/ap_ar_ledger.jsonl` whose `status` is `OPEN` or `PENDING_APPROVAL`. Invoices with any other status (for example `PAID` or `SCHEDULED`) are out of scope and must not appear in the output, although earlier invoices of any status can matter for duplicate detection.

The correct decision for many invoices depends on evidence outside the ledger and the PO: dock receipt notes, Controller amendment approvals in email, buyer chat messages, carrier claim records, FOB terms, vendor bank-change emails and callback logs, and FX rates. Match records across channels using their identifiers and references.

All money in the output is integer USD cents. Use the rounding rule stated in the SOP.

## Output

Write exactly one file: `/app/output/ap_batch_reconciliation_2026-11-05.json`

It must be a UTF-8 JSON object with exactly these top-level keys:

```json
{
  "batch_review_date": "2026-11-05",
  "invoices": [ ... ],
  "summary": { ... }
}
```

### `invoices`

An array with exactly one object per in-scope invoice, sorted by `invoice_no` ascending (plain string sort). Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `invoice_no` | string | Invoice number exactly as recorded on the ledger entry. |
| `vendor_id` | string | The invoice's vendor (`counterparty_id`). |
| `po_id` | string | The invoice's purchase order. |
| `disposition` | string | One of the disposition codes below. |
| `approved_amount_usd_cents` | integer | Amount payable before any early-pay discount, in USD cents. |
| `early_pay_discount_usd_cents` | integer | Early-pay discount in USD cents, or 0. |
| `net_payable_usd_cents` | integer | `approved_amount_usd_cents` minus `early_pay_discount_usd_cents`. |
| `evidence_ids` | array of strings | Record identifiers supporting the decision (see below). |
| `rationale_code` | string | One of the rationale codes below. |

Held or rejected invoices have all three amount fields equal to 0.

### Allowed `disposition` values

Exactly the codes defined by the SOP:

- `APPROVE`
- `APPROVE_EARLY_PAY`
- `APPROVE_SHORT_PAY`
- `HOLD_PRICE_VARIANCE`
- `HOLD_FRAUD_REVIEW`
- `REJECT_DUPLICATE`

### Allowed `rationale_code` values

Choose the single code that names the SOP rule that determined the disposition:

| `rationale_code` | Use when |
|---|---|
| `UNVERIFIED_BANK_CHANGE` | Disposition `HOLD_FRAUD_REVIEW` under SOP Section 8. |
| `DUPLICATE_INVOICE` | Disposition `REJECT_DUPLICATE` under SOP Section 5. |
| `PRICE_TOLERANCE_EXCEEDED` | Disposition `HOLD_PRICE_VARIANCE` under SOP Section 3. |
| `SHORT_RECEIPT_OR_DAMAGE` | Disposition `APPROVE_SHORT_PAY` under SOP Section 4. |
| `EARLY_PAY_DISCOUNT_TAKEN` | Disposition `APPROVE_EARLY_PAY` under SOP Section 6. |
| `APPROVED_AMENDED_PO_PRICE` | Disposition `APPROVE`, and the price check relied on a valid Controller-approved PO amendment (SOP 3.3). |
| `APPROVED_FOB_ORIGIN_CARRIER_CLAIM` | Disposition `APPROVE`, and damaged quantity stayed payable only because of the FOB origin carrier claim exception (SOP 4.2). |
| `APPROVED_FX_CONVERTED` | Disposition `APPROVE`, and the invoice currency is not USD (SOP Section 7). |
| `CLEAN_MATCH` | Disposition `APPROVE` in any other case: price, quantity, and terms matched with no exception above. |

### `evidence_ids`

A sorted (ascending), duplicate-free array of identifiers drawn from the records. Include:

1. The ledger `entry_id` of the invoice under review.
2. The `po_id`.
3. Every `receipt_id` in `receiving_logs.jsonl` for that `po_id`.
4. Every `email_id` whose `refs` mention this `invoice_no`, this `po_id`, or this `vendor_id`.
5. Every chat `msg_id` whose `refs` mention this `invoice_no`, this `po_id`, or this `vendor_id`.
6. Every `amendment_id` recorded in the PO's `po_amendments`.
7. Every carrier claim number (for example a `CLM-` number) cited in the `refs` of those emails or in the warehouse notes of those receipts.
8. The ledger `entry_id` of any earlier AP invoice from the same vendor that the SOP duplicate rule matches to this invoice.

Include only identifiers that exist in the records.

### `summary`

An object with exactly these keys, all amounts integer USD cents:

| Key | Type | Meaning |
|---|---|---|
| `invoice_count` | integer | Number of invoices in `invoices`. |
| `total_approved_usd_cents` | integer | Sum of `approved_amount_usd_cents`. |
| `total_early_pay_discount_usd_cents` | integer | Sum of `early_pay_discount_usd_cents`. |
| `total_net_payable_usd_cents` | integer | Sum of `net_payable_usd_cents`. |
| `counts_by_disposition` | object | Exactly the six disposition codes as keys, each mapped to its integer count (0 if none). |

## Scoring

The result is scored as pass or fail. Every invoice must have the correct disposition, amounts, rationale code, and evidence, and the summary must be exact. Any modified input file, symlink, or malformed output fails.

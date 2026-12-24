# October 2026 SLA Credit Reconciliation (Meridian Industrial Supply Co.)

You are the Account Operations / Billing analyst for Meridian Industrial Supply Co. (all entities and records are fictional and synthetic). Finance needs the October 2026 service level credit reconciliation, prepared as of **2026-11-05**, before credits are issued.

## Inputs (read-only)

Everything you need is under `/app/meridian_data/`:

- `meridian_data/company_profile.json`: company profile, org chart (names, titles, email addresses), key dates.
- `meridian_data/policies/sla_credit_policy.md`: B2B Service Level Credit Policy CS-SLA-2026-03. This is the governing rule set. Read every section.
- `meridian_data/data/support_tickets.jsonl`: support tickets (priority, created_at, first_response_at, resolved_at, pause_windows, incident_id).
- `meridian_data/data/crm_pipeline.jsonl`: customer accounts (sla_tier, arr_cents, renewal_date, custom_contract_riders).
- `meridian_data/data/ap_ar_ledger.jsonl`: AP and AR ledger entries (ledger_type, status, issue_date, due_date, invoice_no).
- `meridian_data/data/emails.jsonl` and `meridian_data/data/chat_messages.jsonl`: internal and external correspondence (maintenance notices, rider confirmations, incident notes).
- Other files in `meridian_data/data/` and `meridian_data/policies/` belong to other Meridian workflows and may be ignored.

Do not modify anything under `/app/meridian_data/`.

## Scope

- Service month: tickets with `created_at` in October 2026 (2026-10-01 through 2026-10-31). Tickets created in November 2026 are out of scope.
- Evaluate every account in `crm_pipeline.jsonl` (all customer accounts), including accounts with no October tickets.
- Reconciliation as-of date: 2026-11-05.

## What to compute

Apply CS-SLA-2026-03 exactly as written. In particular, and without limitation:

1. Pick the clock type (24x7 wall clock or business hours, 08:00 to 18:00 America/New_York, Monday to Friday) and the response and resolution targets for the account's `sla_tier` and the ticket priority.
2. Apply a custom contract rider only when it is countersigned as the policy requires. Check the correspondence, not only the CRM record.
3. Subtract pause windows and qualifying scheduled maintenance windows from the counted clock, counting overlapping exclusions once. Check when each maintenance window was announced, in email or chat.
4. A ticket breaches when response or resolution elapsed time strictly exceeds its target.
5. Group breached tickets into incidents (non-stacking), sum incident credits, apply the monthly cap, and round half-even to the cent. All money is integer USD cents.
6. Decide settlement: NONE, CASH_REFUND, or CREDIT_MEMO_AGAINST_AR (with the AR invoice the memo is applied against), and set the renewal-at-risk flag where the policy requires it.

## Output

Write exactly one file: `/app/output/sla_credit_reconciliation_2026-10.json`

It must be a UTF-8 JSON object with exactly these top-level keys:

```json
{
  "company": "Meridian Industrial Supply Co.",
  "service_month": "2026-10",
  "as_of_date": "2026-11-05",
  "policy_id": "CS-SLA-2026-03",
  "accounts": [ ... ],
  "summary": { ... }
}
```

### `accounts`

One row per evaluated account, for every account in `crm_pipeline.jsonl`, sorted by `account_id` ascending, with no duplicate account_id. Each row is an object with exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `account_id` | string | CRM account id. |
| `sla_tier` | string | Account `sla_tier` from CRM: `ENTERPRISE`, `GROWTH`, or `STANDARD`. |
| `credit_owed_usd_cents` | integer | Final credit owed for October 2026 after incident non-stacking, the monthly cap, and rounding. `0` if none. |
| `settlement_method` | string | `NONE`, `CASH_REFUND`, or `CREDIT_MEMO_AGAINST_AR`. |
| `applied_ar_invoice_no` | string or null | The AR `invoice_no` the credit memo is applied against when settlement is `CREDIT_MEMO_AGAINST_AR`; otherwise `null`. |
| `renewal_at_risk` | boolean | `true` only when the policy renewal flag applies to this account; otherwise `false`. |
| `qualifying_incident_ids` | array of strings | Incident keys of the incidents that earned a credit for this account, sorted ascending. The incident key is the ticket `incident_id` when it is not null, otherwise the `ticket_id` of the breached ticket. |
| `excluded_ticket_ids` | array of strings | October tickets of this account that would breach if elapsed time were measured as raw wall-clock minutes (ignoring pause windows, maintenance exclusions, and business-hours restrictions) but do not breach under CS-SLA-2026-03. Sorted ascending. |
| `rider_id` | string or null | The `rider_id` of the countersigned rider applied to this account; `null` if no countersigned rider applies. |
| `evidence_ids` | array of strings | Record identifiers supporting this row, sorted ascending, no duplicates. Include: (a) the `ticket_id` of every October 2026 ticket of the account; (b) the `email_id` or `msg_id` of every maintenance notice whose window overlaps the interval from `created_at` to `resolved_at` of any October ticket of the account; (c) the `email_id` of every email confirming the applied countersigned rider; (d) `applied_ar_invoice_no` when it is not null; (e) the `msg_id` or `email_id` of every chat message or email whose `refs.incident_id` is one of the account's qualifying incidents. |

### `summary`

An object with exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `accounts_evaluated` | integer | Number of rows in `accounts`. |
| `accounts_with_credit` | integer | Number of rows with `credit_owed_usd_cents` greater than 0. |
| `total_credit_owed_usd_cents` | integer | Sum of `credit_owed_usd_cents` over all rows. |
| `cash_refund_usd_cents` | integer | Sum of credits settled as `CASH_REFUND`. |
| `credit_memo_against_ar_usd_cents` | integer | Sum of credits settled as `CREDIT_MEMO_AGAINST_AR`. |
| `renewal_at_risk_account_ids` | array of strings | Account ids with `renewal_at_risk` true, sorted ascending. |
| `credit_memo_invoice_nos` | array of strings | Non-null `applied_ar_invoice_no` values, sorted ascending. |

Integers must be JSON integers (not strings, not floats, not booleans). Do not add extra keys. The verifier checks the file strictly, account by account and field by field.

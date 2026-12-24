# Meridian Industrial Supply Co. - B2B Service Level Credit Policy

Document ID: CS-SLA-2026-03
Owner: Nadine Kruger, VP Sales, with Legal (Simone Adler)
Effective: 2026-10-01
Credit reconciliation as-of date: 2026-11-05
Service month under review: October 2026 (tickets created 2026-10-01 through 2026-10-31).

## 1. Default SLA targets

Business hours are 08:00 to 18:00 America/New_York, Monday through Friday (10 business hours per business day). 24x7 means continuous wall-clock time.

| Customer tier | Priority | Clock | First response target | Resolution target |
|---|---|---|---|---|
| ENTERPRISE | P1 | 24x7 | 1 hour | 4 hours |
| ENTERPRISE | P2 | 24x7 | 4 hours | 24 hours |
| ENTERPRISE | P3 | business hours | 8 business hours | 30 business hours |
| GROWTH | P1 | 24x7 | 2 hours | 8 hours |
| GROWTH | P2 | business hours | 8 business hours | 20 business hours |
| GROWTH | P3 | business hours | 10 business hours | 50 business hours |
| STANDARD | P1 | 24x7 | 4 hours | 12 hours |
| STANDARD | P2 | business hours | 10 business hours | 30 business hours |
| STANDARD | P3 | business hours | 20 business hours | 70 business hours |

Account tier and sla_tier come from crm_pipeline.jsonl. Monthly recurring fee (MRR) = arr_cents / 12.

## 2. Custom contract riders

2.1 A rider in the account's custom_contract_riders (crm_pipeline.jsonl) overrides the default targets, credit percentages, credit cap, or clock type for the fields it names, but only when the rider is countersigned: an email from both VP Sales (Nadine Kruger) and Legal (Simone Adler) confirming the rider_id must exist in emails.jsonl.

2.2 A rider that is not countersigned, or a sales promise made only in chat, does not override defaults.

## 3. Measuring elapsed time

3.1 Resolution elapsed time runs from created_at to resolved_at. Response elapsed time runs from created_at to first_response_at.

3.2 On a 24x7 clock, elapsed time is wall-clock minutes. On a business-hours clock, elapsed time counts only minutes that fall inside business hours.

3.3 Pause windows: every interval in the ticket pause_windows (waiting on customer) is excluded from both the response and resolution clocks. Subtract only the portion of a pause that falls inside the counted clock (for business-hours clocks, only the business-hours portion of the pause).

3.4 Scheduled maintenance: a maintenance window is excluded from SLA clocks only when it was announced at least 48 hours before the maintenance window start, in email or chat. A window announced less than 48 hours before it starts is not excluded. Excluded maintenance time is subtracted the same way as pause time, and overlapping exclusions are subtracted once.

3.5 A ticket breaches when its resolution elapsed time exceeds the resolution target OR its response elapsed time exceeds the response target. Equality with the target is not a breach.

## 4. Credit amounts

4.1 Default credit for a breached ticket, as a percentage of MRR: P1 breach 10 percent, P2 breach 5 percent, P3 breach 2 percent. A countersigned rider may set different percentages.

4.2 Non-stacking: tickets that share the same incident_id belong to one incident. A ticket with incident_id null is its own incident. Each incident earns one credit equal to the highest credit percentage among its breached tickets. Credits are not summed across tickets of the same incident.

4.3 Sum the incident credits for the account for the service month.

4.4 Monthly credit cap: 15 percent of MRR, or the cap percentage named by a countersigned rider (for example 25 percent). If the sum exceeds the cap, the credit equals the cap.

4.5 Credit cents = MRR cents * percentage / 100, rounded half-even to the cent.

## 5. Settlement

5.1 Default settlement is CASH_REFUND.

5.2 AR netting: if the account has any open AR invoice (ledger_type AR_INVOICE, status OPEN) whose due_date is more than 30 days before the reconciliation as-of date 2026-11-05, the credit is issued as a credit memo applied against the oldest open AR invoice (earliest issue_date, tie broken by lowest invoice_no). Settlement CREDIT_MEMO_AGAINST_AR.

5.3 Renewal flag: if the account renewal_date is on or after 2026-11-05 and no more than 30 days after 2026-11-05 (through 2026-12-05 inclusive), and a credit is owed, flag RENEWAL_AT_RISK for Account Management. The flag does not change the credit amount.

5.4 If no credit is owed, settlement is NONE.

## 6. Output fields

account_id, breached_ticket_ids, incident credits, credit_owed_cents, cap applied, settlement, apply_to_invoice_no, flags.

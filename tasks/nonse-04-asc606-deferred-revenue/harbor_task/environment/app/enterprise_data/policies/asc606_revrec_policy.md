# Helios Cloud Analytics Inc. Revenue Recognition SOP (ASC 606 / ASC 830)

Document ID: FIN-REV-ASC606-2026-03
Owner: Office of the Controller (Controller: Dana Whitfield, dana.whitfield@helios-analytics.example)
Applies to: Q4 2026 close, reporting date 2026-12-31
Functional and reporting currency: USD

This SOP is the authoritative internal policy for the Q4 2026 deferred revenue reconciliation. Where a sales email, side letter, or CRM note conflicts with this SOP, this SOP governs.

## 1. Scope and sources

1.1 In scope: every contract record in `data/contracts.jsonl`, including contracts that ended or were terminated before or during Q4 2026. A contract with zero balances is still reported.
1.2 Evidence lives in `data/billing_invoices.jsonl`, `data/amendments_emails.jsonl`, `data/delivery_milestones.jsonl`, and `data/fx_rates_q4_2026.json`.
1.3 Amounts in the source files are integer minor units of the contract currency (cents). All reconciled output amounts are integer USD cents.
1.4 Q4 2026 is 2026-10-01 through 2026-12-31 inclusive. The opening balance sheet date is 2026-09-30.

## 2. Performance obligations and SSP allocation

2.1 Performance obligation types: `PLATFORM` (subscription, stand-ready, over time), `PREMIUM_SUPPORT` (stand-ready, over time), `IMPLEMENTATION`, and `USAGE_OVERAGE` (variable consideration).
2.2 An `IMPLEMENTATION` obligation is **distinct** only when its `distinct` flag is true. A distinct implementation is satisfied at a point in time: the go-live acceptance signoff date recorded in `delivery_milestones.jsonl` (`milestone_type` = `GO_LIVE_SIGNOFF`). If no signoff is recorded on or before 2026-12-31, none of it is recognized by the reporting date.
2.3 An `IMPLEMENTATION` obligation with `distinct` = false is **not distinct**. It is combined with the PLATFORM obligation into a single combined obligation and recognized ratably over the platform service period (Section 4). It is never recognized upfront at go-live.
2.4 The fixed transaction price of a contract (or segment, Section 5) is allocated to its distinct performance obligations (treating a non-distinct implementation combined with platform as one obligation whose SSP is the sum of the two SSPs) in proportion to standalone selling prices (SSP):

    allocation_i = fixed transaction price x SSP_i / sum(SSP)

   Allocation is performed in contract-currency minor units. Each allocation is rounded half-even to a minor unit, and any residual minor unit is assigned to the obligation with the largest SSP (ties: PLATFORM first). Do not allocate by list price, invoice line, or equal split.
2.5 SSP values are the `ssp_minor` values on the contract elements. SSP does not change after inception unless Section 5 says otherwise.

## 3. Usage overage

3.1 Usage overage is variable consideration allocated entirely to the month in which the usage occurred. It is excluded from the SSP allocation.
3.2 Tiered pricing: each tier in `usage_tiers` applies only to the units within that tier (marginal tiers). `up_to_units` = null means no upper bound. The overage fee for a month is the sum over tiers of (units in tier x `price_minor_per_unit`).
3.3 Usage is recognized on the last day of its usage month. Usage in currency is translated to USD at the monthly average rate of the usage month (Section 7.4).
3.4 Overage for a usage month is normally invoiced in arrears. Overage recognized but not invoiced by the reporting date is a contract asset.

## 4. Over-time recognition and service periods

4.1 Over-time obligations are recognized on a daily basis using exact calendar days. The number of service days is the count of calendar days from `service_start` through `service_end`, inclusive of both dates. 30/360, monthly straight-line, and 365-day conventions are not permitted.
4.2 If a `PROVISIONING_COMPLETE` milestone is later than the contractual `service_start`, the platform (and any obligation coterminous with it) service period begins on the provisioning date. The service end date does not change.
4.3 The service period of a distinct implementation is not relevant; see 2.2.
4.4 Cumulative recognized amount of an over-time obligation through date D:

    if D < period start: 0
    if D >= period end: full allocation
    otherwise: round_half_even(allocation x elapsed days / total service days)

   where elapsed days counts period start through D inclusive. Period revenue equals cumulative at period end minus cumulative at the day before period start.

## 5. Contract modifications and concessions

5.1 A modification, concession, discount, extension, or termination changes accounting only if it is **approved by the Controller**: the record in `amendments_emails.jsonl` has `controller_approved` = true and `approved_by` equal to the Controller. Sales-only emails, customer requests, and side letters without Controller approval are excluded, even if a credit memo or revised invoice was issued. If an unapproved concession produced a credit memo, that credit memo is ignored for revenue and for billings (it is a billing error, not a reduction of transaction price).
5.2 Classification of a Controller-approved modification with effective date M:
   - `ADD_SERVICES`: the added goods or services are distinct.
     - If the additional consideration equals the SSP of the added services, the modification is a **separate contract**. The original contract is unchanged; the added services are accounted for on their own price from their own service start.
     - Otherwise the modification is accounted for **prospectively** (5.3).
   - `TERM_EXTENSION`: extends the subscription. Remaining services are distinct from services already transferred, so it is accounted for **prospectively** (5.3). Never a cumulative catch-up.
   - `PRICE_CHANGE`: changes the fee for the existing subscription term without adding distinct services. The remaining services are not distinct from those already transferred, so it is accounted for as a **cumulative catch-up** (5.4).
   - `EARLY_TERMINATION`: see 5.5.
5.3 Prospective accounting. Let R be the fixed consideration not yet recognized under the pre-modification accounting through the day before M (including amounts not yet billed), plus the additional consideration promised by the modification. Reallocate R to the remaining performance obligations, which are: the not-yet-transferred remainder of each existing obligation, plus any added services. The SSP of a partially satisfied over-time obligation's remainder is its SSP multiplied by remaining service days from M through its service end, divided by its total service days (half-even to minor units). A distinct implementation not yet signed off keeps its full SSP. Allocate R by relative SSP under 2.4. Each over-time remainder is then recognized ratably from M through its (possibly extended) service end. Revenue recognized before M is not adjusted.
5.4 Cumulative catch-up. Recompute the contract as if the modified price had applied from service start: the modified fixed transaction price is allocated under 2.4 (SSPs unchanged), and cumulative revenue through the day before M is recomputed. The difference between recomputed and previously recognized cumulative revenue is recognized (or reversed) on M. From M onward, recognize the modified allocation ratably over the remaining service days to the service end.
5.5 Early termination approved by the Controller: services are provided through the day before the termination effective date. Revenue through that day is recognized under the pre-termination schedule. On the termination effective date, all remaining unrecognized fixed consideration is recognized, less any refund credited to the customer by a Controller-approved credit memo linked to the termination. Ending deferred revenue and contract asset are zero.
5.6 An approved modification that is effective after 2026-12-31 has no effect on the Q4 2026 close.
5.7 A contract has at most one Controller-approved modification effective on or before 2026-12-31. Added services that begin after 2026-12-31 contribute nothing to Q4 revenue.

## 6. Billings, contract liability, and contract asset

6.1 Billings are invoices (`doc_type` = `INVOICE`) and credit memos (`doc_type` = `CREDIT_MEMO`, negative amounts) with `issue_date` on or before the measurement date, excluding credit memos ignored under 5.1.
6.2 For each contract and measurement date D, compare cumulative fixed and usage consideration recognized through D (contract currency) with cumulative billings through D (contract currency).
   - If billings exceed recognized: ending deferred revenue (contract liability) = billings minus recognized; contract asset = 0.
   - If recognized exceeds billings: contract asset (unbilled) = recognized minus billings; deferred revenue = 0.
6.3 Balances are evaluated per contract, never netted across contracts.
6.4 `ending_deferred_revenue_contract_minor` and `ending_contract_asset_contract_minor` are these balances at 2026-12-31 in contract-currency minor units.

## 7. Multi-currency translation (ASC 830)

7.1 Rates are USD per one unit of foreign currency, from `fx_rates_q4_2026.json`.
7.2 Deferred revenue is a **non-monetary liability**. Each billing document is translated at the spot rate on its historical measurement date: the `cash_receipt_date` if cash was received before the `issue_date`, otherwise the `issue_date`. Deferred revenue is **never remeasured** at the 2026-12-31 closing rate. The closing rate is provided for reference only.
7.3 Contract-currency deferred revenue at D is translated using the weighted historical rate of the contract's billings up to D: deferred USD = round_half_even(deferred contract minor x cumulative billed USD / cumulative billed contract minor), where each billing document's USD value is rounded half-even individually.
7.4 Revenue recognized before it is billed is translated at the monthly average rate of the month in which the service or usage occurred. A contract asset is translated the same way, attributing the unbilled amount to the most recent recognition (billings are applied to the earliest recognition first). Point-in-time implementation revenue, when unbilled, uses the monthly average rate of the signoff month.
7.5 USD contracts use rate 1.
7.6 Q4 2026 recognized revenue in USD for a contract is the rollforward plug: opening deferred revenue USD minus opening contract asset USD, plus Q4 billings USD, minus ending deferred revenue USD, plus ending contract asset USD. Q4 billings USD is the sum of billing documents with issue dates from 2026-10-01 through 2026-12-31, translated under 7.2.
7.7 Reporting FX gain or loss on monetary receivables is outside the scope of this reconciliation.

## 8. Rounding

8.1 Every rounding uses round half to even, to the nearest integer minor unit or USD cent.

## 9. Classification codes for reporting

9.1 `fx_translation_basis`:
   - `USD_FUNCTIONAL`: contract currency is USD.
   - `HISTORICAL_BILLING_SPOT`: foreign currency, and the contract has no contract asset at 2026-09-30 or 2026-12-31.
   - `UNBILLED_MONTHLY_AVERAGE`: foreign currency, no billings on or before 2026-12-31.
   - `HISTORICAL_SPOT_AND_UNBILLED_AVERAGE`: foreign currency, has billings, and has a contract asset at 2026-09-30 or 2026-12-31.
9.2 `modification_treatment`:
   - `NONE`: no modification or concession records.
   - `UNAPPROVED_CONCESSION_IGNORED`: modification or concession records exist, none Controller-approved and effective by 2026-12-31.
   - `SEPARATE_CONTRACT`, `PROSPECTIVE_REALLOCATION`, `CUMULATIVE_CATCH_UP`, `EARLY_TERMINATION`: the Controller-approved modification effective by 2026-12-31, classified under 5.2.
   - A Controller-approved modification effective after 2026-12-31 is reported as `NONE` unless unapproved records also exist, in which case `UNAPPROVED_CONCESSION_IGNORED`.

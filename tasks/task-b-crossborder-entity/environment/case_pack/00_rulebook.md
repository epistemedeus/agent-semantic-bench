# Synthetic Cross-Border Compliance Rulebook (v1.0)

> **Benchmark Notice:** 100% synthetic benchmark dataset for compliance reasoning; not legal or tax advice.

This rulebook defines the exact deterministic decision rules for evaluating `CASE-01` through `CASE-06`. Every output field in `/app/output/assessment.json` must follow these rules verbatim.

## 1. Tax Classification Enums

Assign each case exactly one `classification`:
- `FOREIGN_OWNED_SMLLC_DRE`: Domestic single-member LLC 100% owned (directly or indirectly) by a foreign person, treated as a Disregarded Entity (DRE) for the full tax year.
- `FOREIGN_OWNED_US_CCORP`: Domestic C-Corporation with at least one 25%-or-greater foreign shareholder (by vote or value) during the tax year.
- `HYBRID_DRE_TO_PARTNERSHIP`: Domestic LLC that began the tax year as a 100% foreign-owned SMLLC DRE and converted mid-year into a multi-member LLC taxed as a partnership via an executed ownership transfer.

## 2. IRS Form 5472 Rules (Public IRC 6038A / Treas. Reg. 1.6038A-1 & 1.6038A-2)

### Rule R-5472-DRE (Foreign-Owned SMLLC DRE)
- A foreign-owned US SMLLC DRE is treated as a domestic corporation solely for IRC 6038A reporting and must file a **pro-forma Form 1120 with Form 5472 attached** if it has ANY reportable transaction with a foreign related party (including its sole foreign member) during the tax year.
- **Rule R-5472-CAP (Zero Revenue / Owner-Paid Expenses Trap):** Capital contributions, formation fees, registered-agent fees, software/cloud subscriptions, developer registrations, or reimbursements paid by the foreign sole member on behalf of the LLC ARE reportable transactions under Treas. Reg. 1.6038A-2(b)(3)(xi), even when the LLC has $0 gross revenue and no US bank account.
- If a zero-revenue DRE has reportable owner-paid expenses, include reason codes:
  - `DRE_REPORTABLE_OWNER_PAID_EXPENSES`
  - `FORM_5472_REQUIRED_ZERO_REVENUE`

### Rule R-8832-75DAY (Form 8832 75-Day Lookback Window)
- A Form 8832 entity classification election cannot take effect more than **75 calendar days** prior to the IRS filing/postmark date unless an approved Rev. Proc. 2009-41 late-election relief notice is present in the case pack.
- When a Form 8832 requests an effective date > 75 days before its filing/postmark date and no Rev. Proc. 2009-41 approval exists (or IRS Letter 385C rejects the requested effective date), the election is **INVALID** for the requested 2025 tax year, and the entity retains its default `FOREIGN_OWNED_SMLLC_DRE` classification for the full 2025 tax year.
- Include reason codes:
  - `FORM_8832_INVALID_75_DAY_RULE`
  - `RETAINS_DEFAULT_DRE_STATUS`

### Rule R-MMLLC-SPLIT (Mid-Year Conversion from SMLLC DRE to Partnership)
- When a 100% foreign-owned SMLLC executes a binding assignment of membership interest transferring equity to a second member mid-year, the entity converts to a multi-member partnership on the transfer effective date (`classification = "HYBRID_DRE_TO_PARTNERSHIP"`).
- **Pre-transfer DRE short period** (start of year through the day before the transfer effective date): requires a **short-period pro-forma Form 1120 + Form 5472** covering ONLY reportable transactions dated within the pre-transfer DRE period.
- **Post-transfer Partnership period** (transfer effective date through year-end): files **Form 1065** (partnership return). Transactions dated on or after the transfer effective date are **EXCLUDED** from Form 5472 reportable totals.
- Due dates for `HYBRID_DRE_TO_PARTNERSHIP`:
  - `due_date`: Form 1065 primary due date (15th day of the 3rd month after calendar year-end, adjusted under IRC 7503).
  - `extension_due_date`: Form 7004 6-month extension from the nominal Form 1065 due date (adjusted under IRC 7503 if weekend).
  - `short_period_5472_due_date`: 15th day of the 4th month after the end of the pre-transfer short period (e.g., for short period ending 2025-09-30 -> `2026-01-15`). For non-split cases, `short_period_5472_due_date` MUST be `null`.
- Include reason codes:
  - `MIDYEAR_DRE_TO_PARTNERSHIP_CONVERSION`
  - `SHORT_PERIOD_5472_REQUIRED`
  - `POST_TRANSFER_TX_EXCLUDED_FROM_5472` (when any post-transfer ledger row is excluded)
  - `IRC_7503_WEEKEND_DUE_DATE_SHIFT` (when the primary due date shifts off a weekend)

### Rule R-CCORP-25PCT (25%+ Foreign-Owned Domestic C-Corporation)
- A domestic C-corporation with at least one foreign shareholder owning 25% or more (by vote or value) is a reporting corporation under IRC 6038A (`classification = "FOREIGN_OWNED_US_CCORP"`).
- Must file Form 1120 with one Form 5472 per 25%+ foreign related party that had reportable transactions **within the corporation's tax year** (between `tax_year_start` and `tax_year_end` inclusive).
- Transactions with an unrelated foreign shareholder holding strictly less than 25% (and not otherwise related under IRC 267(b)/707(b)(1)/482) are **EXCLUDED** from Form 5472 (`NON_25PCT_SHAREHOLDER_EXCLUDED`).
- Transactions dated outside the tax year (e.g., after `tax_year_end`) are **EXCLUDED** from the current year's Form 5472 (`FYE_OUT_OF_PERIOD_TX_EXCLUDED`).
- Include reason code `CCORP_25PCT_FOREIGN_SHAREHOLDER`.

### Rule R-PENALTY (Statutory Penalty Exposure)
- Under IRC 6038A(d), the base statutory penalty for failing to file a required Form 5472 timely is **$25,000 USD per required Form 5472** (`penalty_exposure_usd = forms_5472_count * 25000`).

## 3. Due Dates and IRC 7503 Weekend Shift Rule

- **Form 1120 / Pro-forma Form 1120 + Form 5472**: 15th day of the 4th month after tax year end (for non-June-30 year-ends).
  - Calendar year ending `2025-12-31` -> nominal due date `2026-04-15` (Wednesday); 6-month Form 7004 extension -> `2026-10-15` (Thursday).
  - Fiscal year ending `2025-05-31` -> nominal due date `2025-09-15` (Monday); 6-month Form 7004 extension -> nominal `2026-03-15` (Sunday) -> shifted under IRC 7503 to `2026-03-16` (Monday)! Include reason code `IRC_7503_WEEKEND_EXTENSION_SHIFT`.
- **Form 1065 (Partnership)**: 15th day of the 3rd month after calendar year end.
  - Calendar year ending `2025-12-31` -> nominal due date `2026-03-15` (Sunday) -> shifted under IRC 7503 to `2026-03-16` (Monday)! Include reason code `IRC_7503_WEEKEND_DUE_DATE_SHIFT`.
  - 6-month Form 7004 extension from nominal March 15 -> `2026-09-15` (Tuesday).

## 4. Currency Conversion and Unit Normalization (Rule R-FX-UNIT)

- Ledger rows in `03_owner_transaction_ledger.csv` carry an `amount_unit` column:
  - `MAJOR`: amount is in whole currency units (e.g., `650.00` USD = 65,000 USD cents; `1200.00` EUR = 1,200 EUR).
  - `MINOR`: amount is already in minor currency units (e.g., `45000` USD MINOR = 45,000 USD cents = $450.00). Whenever a case includes reportable `MINOR` unit rows that must be normalized, include reason code `UNIT_NORMALIZATION_MINOR_TO_CENTS`.
- For non-USD currencies (`EUR`, `GBP`, `CAD`), look up the exact `(tx_date, currency)` row in `05_fx_rates_2025.csv` and multiply the major-unit amount by `usd_per_unit` using exact decimal arithmetic, then multiply by 100 and round to the nearest integer USD cent using `ROUND_HALF_UP`.
- Sum integer USD cents across all reportable transactions for the case to produce `reportable_total_usd_cents`.

## 5. Merchant Payout Eligibility

See `06_merchant_platform_policies.md` for exact Stripe US Merchant Account and Google Play Console Organization rules and reason codes.

## 6. Citations Rule

For each case, `required_citations` must list the exact filenames (sorted alphabetically, deduplicated) from `/app/case_pack/` that were required to determine that case's classification, reportable total, dates, and merchant eligibility:
- Always include `00_rulebook.md`, `01_entity_profiles.json`, and `03_owner_transaction_ledger.csv`.
- Include `02_formation_and_irs_notices.md` if the case relies on EIN/CP 575 confirmation, formation details, or Form 8832 filing dates.
- Include `04_amendments_and_correspondence.md` if the case has a letter, amendment, or platform verification email in that file.
- Include `05_fx_rates_2025.csv` if the case has at least one reportable non-USD transaction.
- Include `06_merchant_platform_policies.md` if the case is applying for Stripe or Google Play (`stripe_eligibility != "NOT_APPLICABLE"` or `play_eligibility != "NOT_APPLICABLE"`).

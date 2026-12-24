# Cross-Border US Entity Compliance and Merchant Payout Assessment

> **Benchmark Notice:** 100% synthetic benchmark dataset for compliance reasoning; not legal or tax advice. All entities, individuals, EINs, addresses, notices, and ledger rows are fictional.

## Objective

Analyze the multi-document case pack located in `/app/case_pack/` and produce a strict, deterministic JSON compliance assessment at:

`/app/output/assessment.json`

Your output must conform to `/app/case_pack/output_schema.json` and apply every rule in `/app/case_pack/00_rulebook.md` and `/app/case_pack/06_merchant_platform_policies.md` across all 6 synthetic entity cases (`CASE-01` through `CASE-06`).

## Case Pack Files

Read every file in `/app/case_pack/` carefully before computing any totals or verdicts. Critical facts (such as late Form 8832 rejections, mid-year membership transfers, D-U-N-S name mismatches, and bank country mismatches) appear in notices and correspondence rather than only in the entity profile table.

- `/app/case_pack/00_rulebook.md` - Authoritative compliance rules, classification enums, due-date and IRC 7503 shift rules, FX and unit conversion rules, and exact reason code taxonomy.
- `/app/case_pack/01_entity_profiles.json` - Entity registry, ownership percentages, tax year end, addresses, and platform applications.
- `/app/case_pack/02_formation_and_irs_notices.md` - Formation filings, EIN notices (CP 575), and Form 8832 filing dates.
- `/app/case_pack/03_owner_transaction_ledger.csv` - Cross-entity transaction ledger with explicit `amount_unit` (`MAJOR` vs `MINOR`), currency, date, and counterparty details.
- `/app/case_pack/04_amendments_and_correspondence.md` - IRS letters, executed membership interest assignments, and platform verification notices.
- `/app/case_pack/05_fx_rates_2025.csv` - Exact transaction-date FX rates (`usd_per_unit`).
- `/app/case_pack/06_merchant_platform_policies.md` - Stripe US Merchant Account and Google Play Console Organization payout eligibility rules.
- `/app/case_pack/output_schema.json` - Strict JSON schema for `/app/output/assessment.json`.
- `/app/case_pack/validate_format.py` - Starter format validator (checks JSON syntax, required keys, and data types ONLY; passing it does not guarantee rule correctness).

## Requirements

1. Compute every case field strictly from the documented rules and cross-referenced source documents.
2. Express all reportable monetary amounts as integer USD cents (`reportable_total_usd_cents`), applying `MAJOR`/`MINOR` unit normalization and exact transaction-date FX rates with per-line `ROUND_HALF_UP` to nearest integer USD cent.
3. Exclude non-reportable transactions (unrelated third parties, sub-25% unrelated foreign shareholders of C-corporations, transactions outside the applicable tax period or after a mid-year conversion to a partnership).
4. Apply IRC 7503 weekend due-date shifts (Saturday/Sunday -> next business day Monday) to both original due dates and 6-month extension due dates.
5. Sort `cases` by `case_id` ascending, sort `reason_codes` and `required_citations` alphabetically with no duplicates, and ensure `portfolio_summary` matches the exact aggregate totals across all 6 cases.
6. Run `python3 /app/case_pack/validate_format.py /app/output/assessment.json` to confirm structural validity before finishing.

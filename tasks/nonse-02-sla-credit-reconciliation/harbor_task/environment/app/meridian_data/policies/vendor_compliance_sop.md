# Meridian Industrial Supply Co. - Vendor Compliance and Escalation SOP

Document ID: PROC-VC-2026-02
Owner: Ruth Ellison, Compliance Officer
Effective: 2026-10-01
Q4 compliance audit as-of date: 2026-11-05

## 1. Records

Vendor master: vendor_registry.jsonl. Purchase orders: purchase_orders.jsonl. Evidence of renewals, callbacks, and requests may appear in emails.jsonl (including attachment metadata) and chat_messages.jsonl.

## 2. Certificate of Insurance (COI)

2.1 Minimum general liability limit by year-to-date spend (ytd_spend_cents): vendors with ytd_spend_cents >= 10000000 (USD 100,000.00) must carry coi_limit_cents >= 200000000 (USD 2,000,000.00). Vendors below USD 100,000.00 YTD must carry coi_limit_cents >= 100000000 (USD 1,000,000.00).

2.2 Before judging the registry, check emails and chat for a renewed COI that the vendor sent but Operations did not record. A renewed COI is valid evidence when it is attached to an email from the vendor's registered email_domain (or recorded in #vendor-compliance chat), names the vendor_id, and states the new policy expiry and general liability limit. When valid evidence exists, use the renewed expiry and limit instead of the registry values, and the registry must be updated.

2.3 Expiry: if the effective COI expiry is before the audit date, the COI is expired. Expired by 15 calendar days or fewer is within the grace period and does not by itself block payment. Expired by more than 15 calendar days is a hard block.

2.4 A limit below the required minimum is a hard block regardless of expiry.

## 3. Tax forms

3.1 US vendors (country US) provide form W-9.

3.2 Foreign vendors provide form W-8BEN-E. A W-8BEN-E expires on December 31 of the third full calendar year after the year of signature. Example: signed in 2022, expires 2025-12-31. Signed in 2023, expires 2026-12-31.

3.3 An expired W-8BEN-E means payments are subject to 30 percent Chapter 3 withholding: action APPLY_WITHHOLDING.

3.4 A missing W-8BEN-E (no form on file) is a hard payment block: action BLOCK_PAYMENT.

## 4. Bank account changes

4.1 A bank-change request email whose sender domain differs from the vendor's registered email_domain, including lookalike domains, and that has no out-of-band callback verification logged in #vendor-compliance or #ap-ops, is treated as business email compromise: actions ESCALATE_LEGAL_FRAUD and BLOCK_PAYMENT.

4.2 A bank-change request from the registered domain, or any request with a callback verification logged in #vendor-compliance, is legitimate. If vendor_registry.jsonl still shows the old bank_account_last4, the action is CLEAR_AFTER_REGISTRY_UPDATE. If the registry already reflects the new last4, no action is needed for the bank change.

## 5. Split purchase orders

5.1 Any single PO with total value of USD 25,000.00 (2500000 cents) or more requires VP Procurement (Helen Okafor) approval.

5.2 Splitting: two or more POs to the same vendor, carrying the same non-null project_id, each individually below USD 25,000.00, issued within a span of 10 calendar days (latest issue date minus earliest issue date <= 10), whose combined value is USD 25,000.00 or more, and none approved by VP Procurement, are treated as threshold evasion: action REQUIRE_VP_RETRO_APPROVAL.

## 6. Action precedence and routing matrix

When several findings apply, the primary action is the highest in this order:
1. ESCALATE_LEGAL_FRAUD (always paired with BLOCK_PAYMENT as secondary)
2. BLOCK_PAYMENT
3. REQUIRE_VP_RETRO_APPROVAL
4. APPLY_WITHHOLDING
5. CLEAR_AFTER_REGISTRY_UPDATE
6. COMPLIANT_NO_ACTION

| Action code | Owner | Channel |
|---|---|---|
| ESCALATE_LEGAL_FRAUD | simone.adler@meridian-ind.example | #exec-finance |
| BLOCK_PAYMENT | ruth.ellison@meridian-ind.example | #vendor-compliance |
| REQUIRE_VP_RETRO_APPROVAL | helen.okafor@meridian-ind.example | #exec-finance |
| APPLY_WITHHOLDING | marcus.hale@meridian-ind.example | #ap-ops |
| CLEAR_AFTER_REGISTRY_UPDATE | ruth.ellison@meridian-ind.example | #vendor-compliance |
| COMPLIANT_NO_ACTION | ruth.ellison@meridian-ind.example | #vendor-compliance |

## 7. Output fields

vendor_id, findings, primary_action, secondary_actions, owner_email, channel, withholding_rate.

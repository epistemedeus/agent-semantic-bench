# Meridian Industrial Supply Co. - Accounts Payable Three-Way Match SOP

Document ID: FIN-AP-3WM-2026-04
Owner: Priya Raman, Controller
Effective: 2026-10-01
AP batch review date (payment run decision date): 2026-11-05
All times in this SOP are US Eastern calendar dates unless stated otherwise.

## 1. Scope and records

This SOP governs every vendor invoice (ledger_type AP_INVOICE) in ap_ar_ledger.jsonl whose status is OPEN or PENDING_APPROVAL as of the AP batch review date. Each invoice is matched against its purchase order (purchase_orders.jsonl, key po_id) and the warehouse dock receipts for that PO (receiving_logs.jsonl, key po_id). Supporting evidence may appear in emails.jsonl and chat_messages.jsonl. The vendor master is vendor_registry.jsonl (key vendor_id, referenced by counterparty_id on AP entries).

Every amount in the AP records that this SOP settles is integer USD cents unless the record carries an explicit currency other than USD (see Section 7).

## 2. Review order and disposition codes

Evaluate each invoice in this order and stop at the first rule that assigns a disposition:

1. HOLD_FRAUD_REVIEW (Section 8, bank-change / BEC hold)
2. REJECT_DUPLICATE (Section 5, duplicate invoice)
3. HOLD_PRICE_VARIANCE (Section 3, price tolerance)
4. APPROVE_SHORT_PAY (Section 4, quantity rule, when payable quantity is below invoiced quantity)
5. APPROVE_EARLY_PAY or APPROVE (Section 6)

Approved amount is the amount payable before any early-pay discount. Net payment is the approved amount minus the early-pay discount. Held or rejected invoices have approved amount 0, discount 0, and net payment 0, and are not scheduled.

## 3. Price tolerance

3.1 The comparison price for a PO line is the PO unit_price_cents, unless a valid PO amendment changes it (Section 3.3).

3.2 For each invoice line, let diff = invoice unit_price_cents minus comparison unit_price_cents. If diff is zero or negative (invoice at or below the PO price), the line passes. If diff is positive, the line passes only when BOTH of the following hold:
- percentage variance: diff / comparison unit price <= 2.0 percent, AND
- extended variance: diff * invoice line qty <= 15000 cents (USD 150.00).
A line that fails either test fails the price check. If any line fails, the invoice disposition is HOLD_PRICE_VARIANCE.

3.3 A PO amendment is valid only when it is recorded in the po_amendments array of the PO record AND it names approved_by equal to the Controller (Priya Raman, priya.raman@meridian-ind.example) AND a Controller email in emails.jsonl confirms the same amendment_id with approval. When valid, the amended unit price replaces the PO unit price for the affected SKU from the amendment effective date.

3.4 Informal approvals do not count. A chat message, a buyer email, or a vendor email promising or accepting a price increase, without a valid Controller-approved PO amendment under 3.3, does not change the comparison price.

3.5 The price check uses invoice line qty. When the invoice is short paid under Section 4, the price check still uses the invoiced line.

## 4. Quantity rule

4.1 For each SKU on the PO, aggregate across all dock receipts for that PO: qty_received, qty_damaged, qty_rejected.

4.2 Damaged quantity is not payable to the vendor, with one exception: when the PO fob_terms is FOB_ORIGIN and a freight-damage carrier claim for that PO is documented (a carrier claim email in emails.jsonl referencing the PO with a claim number, or a receipt warehouse_notes entry citing the same carrier claim number), the carrier bears the loss and damaged quantity remains payable to the vendor.

4.3 Under FOB_DESTINATION the vendor bears risk until delivery, so damaged quantity is never payable, whether or not a carrier claim exists.

4.4 Rejected quantity (quality rejection) is never payable under either FOB term.

4.5 payable_qty = min(po_qty, qty_received - qty_rejected - damaged_deduction), where damaged_deduction is 0 when 4.2 applies and qty_damaged otherwise. payable_qty is never negative.

4.6 If invoice qty <= payable_qty for every line, quantity passes and the approved amount is the invoice total.

4.7 If invoice qty > payable_qty on any line, the invoice is short paid: approved merchandise = sum over lines of min(invoice qty, payable_qty) * invoice unit_price_cents. Freight and tax on the invoice are still payable in full. Approved amount = approved merchandise + freight_cents + tax_cents. Disposition APPROVE_SHORT_PAY (unless a short-paid invoice also qualifies for an early-pay discount, in which case the disposition is APPROVE_EARLY_PAY and the short pay is noted).

## 5. Duplicate invoice detection

5.1 Normalize an invoice number as follows: uppercase; remove every character that is not A-Z or 0-9; if the result ends with a revision suffix (REV, DUP, R, or A) that is immediately preceded by a digit, remove that suffix; then within each run of digits remove leading zeros.

Examples: INV-00482 normalizes to INV482. INV-482-R normalizes to INV482. "inv 00482" normalizes to INV482.

5.2 An invoice is a duplicate when an earlier AP invoice from the same vendor (earlier issue_date, or same issue_date with an earlier entry_id) exists and either:
- the normalized invoice numbers are equal, OR
- the earlier invoice has the same po_id and the same total_cents, and the issue dates are no more than 14 calendar days apart.

5.3 A duplicate is disposition REJECT_DUPLICATE regardless of whether the earlier invoice is PAID or open.

## 6. Early-pay discount (2/10 Net 30)

6.1 A discount applies only when the PO payment_terms is exactly "2/10 Net 30" and the invoice disposition would otherwise be APPROVE or APPROVE_SHORT_PAY.

6.2 Discount clock start = the later of the invoice issue_date and the latest received_date among dock receipts for the PO.

6.3 The discount is earned only when the AP batch review date (2026-11-05) is on or before clock start + 10 calendar days.

6.4 Discount = 2 percent of the approved merchandise subtotal only. Freight and tax are excluded. For a fully approved invoice the approved merchandise subtotal is the invoice subtotal_cents. For a short-paid invoice it is the approved merchandise from 4.7. Round half-even to the cent.

6.5 Net payment = approved amount - discount.

## 7. Foreign-currency invoices

7.1 An invoice whose currency is not USD is converted to USD using policies/fx_rates_oct_nov_2026.json for the invoice issue_date. Rates are USD per one unit of foreign currency.

7.2 Convert the invoice total_cents: USD total = round half-even to the nearest cent of (foreign total_cents * rate). Convert subtotal, tax, and freight the same way for reporting.

7.3 Matching (price and quantity) is performed in the invoice currency against the PO, which is denominated in the same currency. Tolerance amounts stated in USD in Section 3 apply to USD invoices; for a foreign-currency invoice the extended variance test is applied after conversion to USD.

## 8. Bank-change / BEC fraud hold

8.1 A vendor bank-change request is any email received from a vendor or purporting to be from a vendor that asks Meridian to change, update, or redirect payment bank details.

8.2 Compare the sender domain with the vendor's registered email domain in vendor_registry.jsonl (email_domain). A sender domain that differs from the registered domain, including lookalike domains, is a spoof indicator.

8.3 A bank-change request is verified only when an out-of-band phone callback verification is logged in the #ap-ops or #vendor-compliance chat channel, or vendor_registry.jsonl records bank_verified_by for that change.

8.4 Any open invoice for a vendor with an unverified bank-change request received on or before the batch review date is disposition HOLD_FRAUD_REVIEW and MUST NOT be scheduled for payment, even if the three-way match is clean.

## 9. Output fields used by AP review

disposition, approved_amount_cents (USD), discount_cents (USD), net_payment_cents (USD), payable_qty per line, and reason codes.

# Vespera Digital Commerce LLC - Multi-Rail Reconciliation Policy (Nov 2026)

Period: `2026-11-01` to `2026-11-30` (UTC).
Merchant: `Vespera Digital Commerce LLC` (synthetic test entity).

## 1. Strict Currency Segregation (Zero Currency Mixing)

1. Vespera operates three independent settlement rails:
   - `USD` (Stripe): `minor_unit_name = "cents"`, `decimal_places = 2`.
   - `USDC` (Base): `minor_unit_name = "atomic_6dp"`, `decimal_places = 6`.
   - `OUSD` (Tempo): `minor_unit_name = "atomic_6dp"`, `decimal_places = 6`.
2. Balances across `USD`, `USDC`, and `OUSD` MUST NEVER be summed, averaged, or combined into a blended total.
3. The output JSON MUST set `"blended_total_forbidden": true` and MUST NOT contain any top-level or nested blended/combined total keys.
4. Every minor-unit field MUST be an exact JSON integer. Every decimal string field MUST use exact fixed precision (`2` digits after the decimal point for `USD`, `6` digits after the decimal point for `USDC` and `OUSD`).

## 2. Source Merging and Webhook Deduplication

1. Each rail has a CSV export cut off at `2026-11-29T23:59:59Z` and a full-month webhook JSONL stream covering `2026-11-01T00:00:00Z` through `2026-11-30T23:59:59Z`.
2. **Webhook deduplication**: Multiple webhook deliveries can share the same `event_id` (with different `delivery_id` and `received_at` values). Keep only the first occurrence of each `event_id` and drop all subsequent duplicates.
3. Record each rail's dropped duplicate count in `duplicate_events_dropped_count` and the sorted list of deduplicated `event_id` values that had at least one dropped retry in `duplicate_event_ids`. Do NOT add duplicate webhooks to the top-level `discrepancies` array.
4. **CSV + Webhook merge**: After deduplicating the webhook stream, merge CSV rows and unique webhook events by their rail transaction key (`balance_txn_id` for Stripe USD, `tx_hash` for Base USDC, `ledger_tx_id` for Tempo OUSD). Events present in both the CSV and webhook stream represent the same underlying ledger entry and MUST NOT be double-counted. Events settled on `2026-11-30` that appear only in the webhook stream MUST be included in the November reconciliation.

## 3. Per-Rail Accounting Identity and Rules

For every rail, the following exact integer identity MUST hold:

`net_settled_minor = gross_inflow_minor - refunds_minor - disputes_net_minor - fees_minor`

Where all four components (`gross_inflow_minor`, `refunds_minor`, `disputes_net_minor`, `fees_minor`) are non-negative integers representing magnitudes:

### 3.1 Stripe USD Rules
- `gross_inflow_minor`: Sum of settled `charge` gross amounts in cents.
- `refunds_minor`: Sum of settled `refund` amounts in cents (even if a refund causes an over-refund discrepancy, the settled refund debit is still reflected in `refunds_minor`).
- `disputes_net_minor`: Net dispute principal debited in cents. Opening a dispute debits the disputed principal (`dispute_open`). Winning a dispute (`dispute_won`) reverses and returns that principal to Vespera (net principal debit = `0`). Losing a dispute (`dispute_lost`) leaves the principal permanently debited.
- `fees_minor`: Sum of all charge processing fees PLUS all dispute fees (`1500` cents per opened dispute). Under Vespera's Standard Stripe US pricing, the `1500` cent dispute fee is **NOT refunded** when a dispute is won (`fee_refunded_cents = 0`).
- Original charge processing fees are NOT refunded on partial or full refunds.

### 3.2 Base USDC Rules
- `gross_inflow_minor`: Sum of all settled inbound ERC-20 USDC transfers to Vespera's Base settlement address in `atomic_6dp` (including orphan on-chain deposits that actually arrived in the treasury wallet).
- `refunds_minor`: Sum of all settled outbound USDC refund transfers in `atomic_6dp`.
- `disputes_net_minor`: `0` (on-chain transfers have no chargeback disputes).
- `fees_minor`: Sum of all facilitator and gas fee deductions in `atomic_6dp` across inbound and outbound transfers.
- `matched_order_count`: Count of unique settled orders matched to `internal_order_ledger.csv` on this rail (exclude unmatched orphan on-chain deposits).

### 3.3 Tempo OUSD Rules
- `gross_inflow_minor`: Sum of all settled inbound OUSD payments in `atomic_6dp` (including orders misrecorded under another rail in the CRM ledger that actually settled on Tempo OUSD).
- `refunds_minor`: Sum of all settled outbound OUSD refunds in `atomic_6dp`.
- `disputes_net_minor`: `0`.
- `fees_minor`: Tempo charges a protocol fee specified by `protocol_fee_bps` on each settlement (`0` on refunds). Compute each transaction's integer fee as:
  `Decimal(gross_atomic) * Decimal(protocol_fee_bps) / Decimal(10000)`
  quantized to an integer (`Decimal("1")`) using **banker's rounding (`ROUND_HALF_EVEN`)**. Sum the rounded integer fees per transaction. Do NOT round only at the rail aggregate level and do NOT use truncation or `ROUND_HALF_UP`.

## 4. Discrepancy Classification Rules

Sort the top-level `discrepancies` array ascending by `discrepancy_id`, where:

`discrepancy_id = "{code}:{rail}:{reference_id}"`

Classify the following three discrepancy types:

1. **`DISCREPANCY_OVER_REFUND`**:
   - Trigger: For a Stripe USD charge, `settled_refund_cents + net_dispute_principal_cents > gross_charge_cents`.
   - `rail`: `"USD"`.
   - `reference_id`: the Stripe `charge_id` (e.g., `ch_vesp_1003`).
   - `delta_minor`: `(settled_refund_cents + net_dispute_principal_cents) - gross_charge_cents`.

2. **`DISCREPANCY_UNMATCHED_ONCHAIN`**:
   - Trigger: A settled inbound Base USDC transfer has no matching order in `internal_order_ledger.csv`.
   - `rail`: `"USDC"`.
   - `reference_id`: the on-chain `tx_hash`.
   - `delta_minor`: the settled inbound `gross_atomic` of that orphan transfer.

3. **`DISCREPANCY_RAIL_MISMATCH`**:
   - Trigger: An order in `internal_order_ledger.csv` has a `recorded_rail` that differs from the actual rail where its `settlement_ref` settled.
   - Accounting rule: Attribute the order's revenue, fees, and `matched_order_count` **strictly to the actual settlement rail**, NEVER to the misrecorded CRM rail.
   - `rail`: the **actual settlement rail** (e.g., `"OUSD"`).
   - `reference_id`: the `order_id` (e.g., `ORD-4019`).
   - `delta_minor`: the settled `gross_atomic` on the actual settlement rail.

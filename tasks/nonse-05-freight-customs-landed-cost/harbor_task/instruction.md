# Freight Customs Tariff and Landed-Cost Discrepancy Audit, 40 Shipments

You are the import compliance analyst for Cascadia Robotics & Motion Components Inc. (a fictional company; all records are synthetic). You are working inside `/app`. The company records are under `/app/enterprise_data/`:

- `enterprise_data/company_profile.json`: company, suppliers, staff.
- `enterprise_data/data/shipments.jsonl`: the 40 import shipments `SHP-2026-001` through `SHP-2026-040`.
- `enterprise_data/data/broker_invoices.jsonl`: customs broker and freight forwarder invoices and charge lines.
- `enterprise_data/data/customs_rulings_emails.jsonl`: CBP binding rulings, USMCA certification of origin emails, terminal congestion notices, exam notices, shortage amendments, and broker correspondence.
- `enterprise_data/data/chat_logistics.jsonl`: `#import-ops` and `#customs-compliance` chat logs.
- `enterprise_data/data/hts_tariff_schedule.json`: duty rates, Section 301 surtax, USMCA preference, MPF, HMF, demurrage rate, exam fee.
- `enterprise_data/data/fx_rates_customs.json`: weekly customs entry FX rates.
- `enterprise_data/policies/landed_cost_audit_sop.md`: the governing SOP (Document ID LOG-LC-AUD-2026-07). Read it in full. It is authoritative.

Treat everything under `/app/enterprise_data/` as read-only. Do not modify, move, or replace any input file, and do not create symlinks anywhere in `/app`.

## Task

Audit every one of the 40 shipments. For each shipment, recompute the customs value, the audited HTS classification, duty, MPF, HMF, freight, insurance, demurrage, and exam fee that Cascadia should bear, compare them with what the broker billed, and decide the disposition under the SOP.

The correct result for many shipments depends on evidence outside the shipment record and the broker invoice: CBP rulings, USMCA certification emails, congestion notices and rescissions, exam notices, DDP confirmations, and short-landed notes in chat. Match records across files using their identifiers and `refs`.

All money in the output is integer USD cents. Use the rounding and conversion rules in the SOP.

## Output

Write exactly one file: `/app/output/landed_cost_audit_40_shipments.json`

It must be a UTF-8 JSON object with exactly these top-level keys:

```json
{
  "audit_name": "landed_cost_audit_40_shipments",
  "importer": "Cascadia Robotics & Motion Components Inc.",
  "shipments": [ ... ],
  "summary": { ... }
}
```

### `shipments`

An array with exactly one object per shipment, sorted by `shipment_id` ascending (plain string sort). Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `shipment_id` | string | Shipment identifier. |
| `supplier_id` | string | Supplier on the shipment record. |
| `incoterm` | string | Incoterm on the shipment record. |
| `transport_mode` | string | `OCEAN` or `AIR`. |
| `audited_hts_code` | string | HTS code after applying any applicable CBP binding ruling. |
| `audited_customs_value_usd_cents` | integer | Customs value per SOP Section 3. |
| `audited_duty_usd_cents` | integer | Duty payable by Cascadia. |
| `audited_mpf_usd_cents` | integer | MPF payable by Cascadia. |
| `audited_hmf_usd_cents` | integer | HMF payable by Cascadia. |
| `audited_freight_usd_cents` | integer | International freight payable by Cascadia to the broker. |
| `audited_insurance_usd_cents` | integer | Insurance payable by Cascadia to the broker. |
| `audited_demurrage_usd_cents` | integer | Demurrage payable by Cascadia. |
| `audited_exam_fee_usd_cents` | integer | Customs exam fee payable by Cascadia. |
| `audited_broker_charges_usd_cents` | integer | Sum of the seven audited charge components above (SOP 12.1). |
| `audited_total_landed_cost_usd_cents` | integer | Customs value plus audited broker charges (SOP 12.2). |
| `billed_total_usd_cents` | integer | Sum of all broker invoice lines for the shipment (SOP 12.3). |
| `variance_usd_cents` | integer | Billed total minus audited broker charges (SOP 12.4). May be negative. |
| `disposition` | string | One of the disposition codes below. |
| `evidence_ids` | array of strings | Record identifiers supporting the audit (see below). |

### Allowed `disposition` values

Exactly the codes defined by SOP Section 12:

- `NO_DISCREPANCY`
- `DISPUTE_DDP_SELLER_LIABLE`
- `DISPUTE_HTS_RECLASSIFICATION`
- `DISPUTE_USMCA_PREFERENCE`
- `DISPUTE_HMF_NOT_APPLICABLE`
- `DISPUTE_MPF_MIN_MAX`
- `DISPUTE_DEMURRAGE_FREE_TIME`
- `DISPUTE_DUPLICATE_CHARGE`
- `DISPUTE_SHORT_LANDED`
- `DISPUTE_OTHER`

### `evidence_ids`

A sorted (ascending), duplicate-free array of identifiers drawn from the records. Include:

1. The `shipment_id`.
2. Every `invoice_id` in `broker_invoices.jsonl` for this shipment, and every `line_id` on those invoices.
3. Every `email_id` in `customs_rulings_emails.jsonl` whose `refs.shipment_id` is this shipment.
4. Every chat `msg_id` in `chat_logistics.jsonl` whose `refs.shipment_id` is this shipment.
5. If a CBP binding ruling applies to this shipment under SOP 4.2: the `email_id` of that ruling email and its `ruling_id`.

Include only identifiers that exist in the records.

### `summary`

An object with exactly these keys, all amounts integer USD cents:

| Key | Type | Meaning |
|---|---|---|
| `shipment_count` | integer | Number of shipments in `shipments` (40). |
| `total_audited_duty_usd_cents` | integer | Sum of `audited_duty_usd_cents`. |
| `total_audited_mpf_usd_cents` | integer | Sum of `audited_mpf_usd_cents`. |
| `total_audited_hmf_usd_cents` | integer | Sum of `audited_hmf_usd_cents`. |
| `total_audited_demurrage_usd_cents` | integer | Sum of `audited_demurrage_usd_cents`. |
| `total_audited_landed_cost_usd_cents` | integer | Sum of `audited_total_landed_cost_usd_cents`. |
| `total_billed_usd_cents` | integer | Sum of `billed_total_usd_cents`. |
| `total_variance_usd_cents` | integer | Sum of `variance_usd_cents`. |
| `total_dispute_claim_usd_cents` | integer | Sum of `variance_usd_cents` over shipments whose disposition is not `NO_DISCREPANCY` and whose variance is positive (SOP 12.7). |
| `counts_by_disposition` | object | Exactly the ten disposition codes as keys, each mapped to its integer count (0 if none). |

## Scoring

The result is scored as pass or fail. Every shipment must have the correct audited amounts, classification, variance, disposition, and evidence, and the summary must be exact. Any modified input file, symlink, or malformed output fails.

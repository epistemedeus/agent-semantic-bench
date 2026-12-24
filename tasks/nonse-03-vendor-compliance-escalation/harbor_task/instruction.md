# Q4 Vendor Compliance Audit and Escalation (as of 2026-11-05)

You are the Vendor Compliance and Procurement Risk analyst for Meridian Industrial Supply Co. (fictional, fully synthetic records). Compliance Officer Ruth Ellison has asked for the Q4 vendor compliance audit as of **2026-11-05**.

All source records are read-only under `/app/meridian_data/`:

| Path | Contents |
|---|---|
| `/app/meridian_data/company_profile.json` | Org chart, roles, channels, key dates |
| `/app/meridian_data/policies/vendor_compliance_sop.md` | Governing SOP (PROC-VC-2026-02): COI tiers and grace, tax forms, bank changes, split POs, precedence and routing |
| `/app/meridian_data/data/vendor_registry.jsonl` | Vendor master and compliance fields (27 vendors) |
| `/app/meridian_data/data/emails.jsonl` | Corporate mail archive, including attachment metadata |
| `/app/meridian_data/data/chat_messages.jsonl` | Internal chat export (`#vendor-compliance`, `#ap-ops`, `#exec-finance`, ...) |
| `/app/meridian_data/data/purchase_orders.jsonl` | PO register (`project_id`, `approved_by`, `total_cents`, `issue_date`) |
| other files in `/app/meridian_data/data/` | Ledger, receiving, CRM, support records (context) |

Do not modify anything under `/app/meridian_data/`.

## Your job

Evaluate **every one of the 27 vendors** in `vendor_registry.jsonl` against `policies/vendor_compliance_sop.md` as of 2026-11-05. The registry alone is not authoritative: SOP section 2.2 requires checking email and chat for renewed COIs that were never recorded, section 4 requires checking bank-change request emails and out-of-band callback logs, and section 5 requires checking purchase orders for split-PO threshold evasion. Apply the SOP exactly, including the spend-tiered COI minimums, the 15 calendar day COI grace period, the W-8BEN-E expiry rule, the 10 calendar day split-PO span, the action precedence order, and the routing matrix.

## Output

Write exactly one file: `/app/output/vendor_compliance_escalations_2026-11-05.json` (UTF-8 JSON object).

### Top level

| Key | Type | Value |
|---|---|---|
| `audit_as_of` | string | `"2026-11-05"` |
| `vendors` | array | One object per vendor, all 27 vendors, sorted by `vendor_id` ascending |
| `summary` | object | See below |

### Each `vendors` entry (exactly these keys)

| Key | Type | Rule |
|---|---|---|
| `vendor_id` | string | e.g. `"VEND-001"` |
| `legal_name` | string | `legal_name` from the vendor registry, unchanged |
| `primary_action` | string | One of `ESCALATE_LEGAL_FRAUD`, `BLOCK_PAYMENT`, `REQUIRE_VP_RETRO_APPROVAL`, `APPLY_WITHHOLDING`, `CLEAR_AFTER_REGISTRY_UPDATE`, `COMPLIANT_NO_ACTION`, chosen by SOP section 6 precedence |
| `secondary_actions` | array of strings | Every other applicable action, ordered by the SOP section 6 precedence. SOP 4.1 pairs `ESCALATE_LEGAL_FRAUD` with `BLOCK_PAYMENT` as a secondary action. `[]` if none. Never contains `COMPLIANT_NO_ACTION` or the primary action |
| `withholding_rate_bps` | integer | `3000` when `APPLY_WITHHOLDING` applies to the vendor (primary or secondary), otherwise `0` |
| `escalation_owner_email` | string | Owner for the primary action from the SOP section 6 routing matrix |
| `escalation_channel` | string | Channel for the primary action from the SOP section 6 routing matrix |
| `finding_codes` | array of strings | Sorted ascending, unique, from the vocabulary below. `[]` for a vendor with no findings |
| `evidence_ids` | array of strings | Sorted ascending, unique record identifiers supporting the determination (see below) |

### Finding code vocabulary

| Code | Meaning |
|---|---|
| `COI_RENEWED_NOT_RECORDED` | A valid renewed COI (SOP 2.2) supersedes registry values that were expired or below the minimum, and the renewed COI is itself compliant |
| `COI_LIMIT_BELOW_MINIMUM` | Effective COI general liability limit is below the minimum required for the vendor's YTD spend tier (SOP 2.1, 2.4) |
| `COI_EXPIRED_BEYOND_GRACE` | Effective COI expired more than 15 calendar days before 2026-11-05 (SOP 2.3) |
| `COI_EXPIRED_IN_GRACE` | Effective COI expired 1 to 15 calendar days before 2026-11-05 (SOP 2.3, informational, not an action by itself) |
| `W8BENE_EXPIRED` | Foreign vendor whose W-8BEN-E expired before 2026-11-05 (SOP 3.2, 3.3) |
| `W8BENE_MISSING` | Foreign vendor with no W-8BEN-E on file (SOP 3.4) |
| `BANK_CHANGE_BEC_SUSPECTED` | Bank-change request from a non-registered sender domain with no out-of-band callback verification (SOP 4.1) |
| `BANK_CHANGE_VERIFIED_REGISTRY_STALE` | Legitimate bank change whose new account is not yet reflected in the registry (SOP 4.2) |
| `SPLIT_PO_THRESHOLD_EVASION` | Split POs meeting every SOP 5.2 condition |

### Evidence identifiers

- Always include the vendor's own `vendor_id` (the vendor master row).
- Include the `email_id` of every email that is evidence for a finding: a renewed COI email, or a bank-change request email.
- Include the `msg_id` of every chat message that is evidence for a finding: callback call attempts and callback verifications for that vendor, chat records showing that no callback was done, and chat admissions of PO splitting.
- Include the `po_id` of every PO in a split-PO group.
- For a vendor with no findings, `evidence_ids` is exactly `[vendor_id]`.
- Record identifiers look like `EML-0001`, `MSG-0001`, `PO-2026-0001`, `VEND-001`.

### `summary` (exactly these keys)

| Key | Type | Rule |
|---|---|---|
| `vendors_evaluated` | integer | Number of entries in `vendors` |
| `vendors_requiring_action` | integer | Number of entries whose `primary_action` is not `COMPLIANT_NO_ACTION` |
| `primary_action_counts` | object | Exactly the six action codes as keys, each mapped to the count of vendors with that `primary_action` (use `0` when none) |

## Example shape (illustrative values only)

```json
{
  "audit_as_of": "2026-11-05",
  "vendors": [
    {
      "vendor_id": "VEND-001",
      "legal_name": "Example Vendor Name",
      "primary_action": "COMPLIANT_NO_ACTION",
      "secondary_actions": [],
      "withholding_rate_bps": 0,
      "escalation_owner_email": "owner@example.invalid",
      "escalation_channel": "#example-channel",
      "finding_codes": [],
      "evidence_ids": ["VEND-001"]
    }
  ],
  "summary": {
    "vendors_evaluated": 27,
    "vendors_requiring_action": 0,
    "primary_action_counts": {
      "APPLY_WITHHOLDING": 0,
      "BLOCK_PAYMENT": 0,
      "CLEAR_AFTER_REGISTRY_UPDATE": 0,
      "COMPLIANT_NO_ACTION": 27,
      "ESCALATE_LEGAL_FRAUD": 0,
      "REQUIRE_VP_RETRO_APPROVAL": 0
    }
  }
}
```

The example is a format illustration, not an audit result. Grading is exact: every vendor, action, rate, owner, channel, finding code, evidence identifier, and summary count must match the SOP outcome.

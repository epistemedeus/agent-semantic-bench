# Cloud Commitment Reconciliation SOP

Document ID: FIN-CLOUD-RECON-2026-11
Owner: Finance Operations, Stratos Data Systems Inc. (fictional; all data synthetic)
Applies to: monthly reconciliation of AWS Reserved Instances, AWS Compute Savings Plans, and GCP Committed Use Discounts against usage, cost-center chargebacks, and cloud invoices.
Period: November 2026, 2026-11-01T00:00:00Z to 2026-12-01T00:00:00Z, 30 days, 720 hours.

## 1. Inputs and units

- `data/commitments.jsonl`: commitments. `hourly_recurring_cents` plus `upfront_amortized_hourly_cents` is the effective hourly cost of an RI or resource CUD. Savings Plans and spend-based CUDs carry `commitment_hourly_cents`.
- `data/hourly_usage_summary.jsonl`: one row per usage group per UTC day. `instance_hours` = `instance_count` x `hours_running`. Rates are integer USD cents per instance-hour: `on_demand_hourly_cents`, `savings_plan_hourly_cents` (AWS), `cud_hourly_cents` (GCP).
- `data/cloud_invoices.jsonl`: vendor invoice lines for November 2026.
- `data/finops_emails.jsonl` and `data/chat_finops.jsonl`: correspondence that can modify or clarify commitments, credits, and disputes.
- All money is integer USD cents. Every rounded value uses round half to even.

## 2. Normalization factors

AWS and GCP size flexibility use these normalization factors:

| instance size | factor |
|---|---|
| large | 4 |
| xlarge | 8 |
| 2xlarge | 16 |
| 4xlarge | 32 |

Normalized units = instance count x factor.

## 3. Commitment configuration changes

A convertible RI exchange confirmed in correspondence takes effect at the stated UTC instant. Split the month at that instant: usage before the instant is matched against the original configuration and cost, usage from the instant onward against the new configuration and cost. For CMT-03 the exchange is effective 2026-11-16T00:00:00Z, so November 1 to 15 (360 hours) use the original configuration and November 16 to 30 (360 hours) use the exchanged configuration. The commitment cost of a changed commitment is the sum over its configuration segments of segment hours x segment effective hourly cost.

## 4. Eligibility

A usage row can consume an RI or resource CUD only if all of the following hold:

1. Same provider and same region, and the usage date falls inside the commitment's active configuration segment.
2. Same instance family.
3. Same operating system. Windows usage cannot consume a Linux commitment, and Linux usage cannot consume a Windows commitment.
4. Same tenancy. Dedicated tenancy usage cannot consume a default tenancy commitment.
5. Regional RIs and GCP resource-based CUDs have instance-size flexibility: any size in the table in Section 2 matches, measured in normalized units.
6. Zonal RIs do not have instance-size flexibility: the availability zone and the exact instance size must match. A zonal RI is measured in instance-hours of its own size.
7. Sharing: an unshared commitment covers only usage of its owning cost center. A shared commitment covers its owner's usage first.

AWS Compute Savings Plans apply to any remaining AWS compute usage after RIs, in any region, family, size, operating system, and tenancy. GCP spend-based CUDs apply to any remaining GCP compute usage after resource-based CUDs.

## 5. Application order

Process each UTC day independently. Within a day:

1. Zonal RIs, ascending `commitment_id`.
2. Regional RIs (including convertible RIs in their active configuration) and GCP resource-based CUDs, ascending `commitment_id`.
3. AWS Compute Savings Plan, then GCP spend-based CUD.

For each RI or resource CUD, allocate in this order: the owning cost center's eligible usage first (ascending `usage_id`), then, if shared, other cost centers' eligible usage in the priority order CC-CORE, CC-ML, CC-DATA, CC-EDGE, CC-SEC, CC-SANDBOX (ascending `usage_id` within a cost center). Partial coverage of a usage row is allowed.

For the Savings Plan and the spend-based CUD, apply to remaining uncovered eligible usage in order of highest discount percentage first, where discount percentage = (on-demand rate minus commitment rate) / on-demand rate. Ties are broken by ascending `usage_id`. The commitment is consumed at the commitment rate (`savings_plan_hourly_cents` or `cud_hourly_cents`) of the covered usage. If the remaining hourly commitment cannot cover a whole instance-hour, it covers a fractional instance-hour equal to remaining commitment divided by the commitment rate.

## 6. Utilization and unused waste

- Capacity of an RI or resource CUD over the month = sum over active hours of normalized units per hour (regional and resource CUD) or instance count per hour (zonal). Used capacity is measured in the same units.
- Capacity of a Savings Plan or spend-based CUD = `commitment_hourly_cents` x active hours. Used capacity = commitment-rate cost of covered usage, in cents.
- `utilization_bps` = round half even(used capacity x 10000 / capacity).
- Commitment cost = effective hourly cost x active hours (see Section 3 for changed commitments).
- `utilized_commitment_usd_cents` = round half even(commitment cost x used capacity / capacity).
- `unused_waste_usd_cents` = commitment cost minus `utilized_commitment_usd_cents`.

## 7. Cost-center chargeback

For each commitment, the utilized commitment cost is split across the cost centers whose usage consumed it, in proportion to the capacity each consumed: share = round half even(utilized cost x consumed by cost center / used capacity). Any rounding residual (positive or negative) is assigned to the consuming cost center with the largest consumed capacity, ties broken by cost center name ascending.

For each cost center:

- `commitment_covered_usd_cents`: sum of its shares of utilized commitment cost.
- `on_demand_usd_cents`: on-demand cost of usage not covered by any commitment. A fractional uncovered instance-hour costs the fraction times the on-demand rate; round half even per usage row.
- `unused_commitment_waste_usd_cents`: unused waste of every commitment owned by this cost center. Unused commitment waste is charged back to the OWNING cost center only, never split pro rata across consumers.
- `marketplace_usd_cents`: AWS Marketplace invoice lines naming this cost center.
- `edp_discount_usd_cents`: the 12 percent EDP discount, computed as round half even(12 percent x AWS first-party charges of this cost center), where AWS first-party charges = shares of utilized AWS commitment cost + uncovered AWS on-demand + unused waste of AWS commitments owned by this cost center. EDP applies ONLY to first-party AWS services. It NEVER applies to AWS Marketplace charges and never to GCP charges.
- `net_chargeback_usd_cents` = commitment_covered + on_demand + unused_commitment_waste + marketplace minus edp_discount.

## 8. Invoice adjustments

Review the November invoice lines and correspondence for:

- Duplicate charges: a repeated fee line is an overcharge for the duplicated amount (`DUPLICATE_CHARGE`, provider AWS or GCP).
- Approved credits issued by credit memo but not applied to the November invoice (`UNAPPLIED_CREDIT_MEMO`).
- EDP credit check: the expected EDP credit on the AWS invoice equals round half even(12 percent x sum of AWS first-party lines), excluding Marketplace lines and excluding the EDP credit line itself. A duplicated fee line counts only once in the EDP base. If the invoiced EDP credit differs from the expected credit, report the difference (`EDP_BASE_ERROR`); the amount is the absolute difference.

## 9. Evidence

Cite record identifiers: commitment IDs, invoice line IDs, email IDs, chat message IDs, and this SOP's document ID `FIN-CLOUD-RECON-2026-11`.

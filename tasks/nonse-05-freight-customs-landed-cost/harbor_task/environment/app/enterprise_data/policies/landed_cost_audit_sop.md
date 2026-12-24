# Landed Cost and Customs Charge Audit SOP

Document ID: LOG-LC-AUD-2026-07
Owner: Customs Compliance, Cascadia Robotics & Motion Components Inc. (fictional company; all records are synthetic)
Scope: all 40 import shipments SHP-2026-001 through SHP-2026-040 in `data/shipments.jsonl`.

This SOP is authoritative. Where a broker invoice, email, or chat message conflicts with this SOP, this SOP wins.

## 1. Sources

- `data/shipments.jsonl`: one record per shipment (Incoterm, transport mode, entry date, declared HTS code, commercial invoice currency, FOB value, freight, insurance, carton count, containers, free time, discharge and gate-out dates).
- `data/broker_invoices.jsonl`: customs broker and forwarder invoices with charge lines (`DUTY`, `MPF`, `HMF`, `FREIGHT`, `INSURANCE`, `DEMURRAGE`, `CUSTOMS_EXAM`). All broker lines are in USD cents.
- `data/customs_rulings_emails.jsonl`: CBP binding rulings, USMCA certification of origin emails, terminal congestion notices, exam notices, shortage amendments, and broker correspondence. The `type` field classifies each email.
- `data/chat_logistics.jsonl`: `#import-ops` and `#customs-compliance` chat logs.
- `data/hts_tariff_schedule.json`: base duty rates, Section 301 surtax by origin, USMCA preference, MPF and HMF parameters, demurrage rate, exam fee.
- `data/fx_rates_customs.json`: weekly customs entry FX rates (USD per one unit of foreign currency), keyed by the Monday that starts the week.

## 2. Rounding and currency conversion

2.1 Every amount in the shipment record that ends in `_cents` is in hundredths of the commercial invoice currency (`commercial_invoice_currency`), including JPY, KRW, and TWD amounts.

2.2 Convert a foreign-currency amount to USD cents by multiplying it by the weekly rate for the Monday on or before the shipment `entry_date`. USD amounts are not converted.

2.3 Round every converted or computed money amount to integer USD cents with round half to even (banker's rounding). Round each component separately, then sum. Never round half up.

## 3. Customs value

3.1 US customs value is the FOB value of the goods. International freight and insurance are never included in customs value, whatever the Incoterm (FOB, CIF, DDP, EXW).

3.2 Customs value in USD cents = `fob_value_cents` converted per Section 2.

3.3 Short-landed goods: if a chat message referencing the shipment states that "N of M cartons short-landed" and the cartons were written off, the customs value is reduced to the cartons actually landed: multiply the USD customs value by (carton_count - N) / carton_count, then round half to even. M must equal the shipment `carton_count`.

## 4. Classification

4.1 Start from the declared `hts_code` on the shipment.

4.2 A CBP binding ruling email (`type` = `CBP_RULING`) that names the shipment's supplier (`refs.supplier_id`) and states that merchandise "entered under HTS X" is "properly classified under HTS Y" replaces the declared code X with Y for every shipment of that supplier declared under X. Apply the ruling even if the broker entered the declared code.

## 5. Duty

5.1 Duty rate = base duty rate of the audited HTS code plus the Section 301 surtax for that HTS code if `origin_country` is `CN`. No other origin has a Section 301 surtax.

5.2 USMCA preference: if `origin_country` is `MX` or `CA` and a valid signed USMCA certification of origin is on file for the shipment, the duty rate is 0 percent. A certification is valid only if an email referencing the shipment (`type` = `USMCA_COO`) states that the certification is signed. An unsigned draft is not valid, even if the supplier promises to send a signed original later. Case does not matter.

5.3 Audited duty = customs value x duty rate, rounded half to even.

## 6. Merchandise Processing Fee (MPF) and Harbor Maintenance Fee (HMF)

6.1 MPF = customs value x 0.003464, rounded half to even, then raised to the minimum of 3271 cents if lower and lowered to the maximum of 63462 cents if higher. The minimum and maximum apply per formal entry (one entry per shipment).

6.2 HMF = customs value x 0.00125, rounded half to even, for `transport_mode` = `OCEAN` only. HMF is never charged on `AIR` shipments. An HMF line billed on an air shipment is an overcharge.

## 7. International freight and insurance

7.1 `FOB` and `EXW`: Cascadia bears international freight and insurance. Audited freight and insurance are the shipment amounts converted per Section 2.

7.2 `CIF` and `DDP`: the seller bears international freight and insurance. Audited freight and insurance payable to the broker are 0.

## 8. Incoterm DDP

8.1 Under DDP the seller is the importer of record's cost bearer for US duty, MPF, and HMF, as well as freight and insurance. Any duty, MPF, or HMF the broker bills to Cascadia on a DDP shipment is an overcharge owed by the seller.

8.2 For DDP shipments the audited duty, MPF, and HMF payable by Cascadia are 0.

## 9. Demurrage

9.1 Demurrage applies to `OCEAN` shipments only. Air shipments have no demurrage.

9.2 Days held = `gate_out_date` minus `port_discharge_date`, in calendar days.

9.3 Allowed free days = `free_time_days`, plus 3 if a terminal congestion notice (`type` = `CONGESTION_NOTICE`) referencing the shipment extended free time by 3 days and no later email (`type` = `CONGESTION_RESCINDED`) rescinded that notice. A general slowdown mentioned in chat without a terminal notice does not extend free time.

9.4 Chargeable days = max(0, days held - allowed free days).

9.5 Audited demurrage = chargeable days x `container_count` x 17500 cents.

## 10. Customs exam fee

10.1 The exam fee of 28500 cents is payable only if a CBP exam email (`type` = `CBP_EXAM`) referencing the shipment records a completed exam. An exam fee billed without such an email is an overcharge.

## 11. Duplicate charges

11.1 If the same `charge_type` appears on more than one line for the same shipment (on one invoice or across invoices), only the first line is valid. Every later line of that charge type is a duplicate and is an overcharge. Duplicates still count in the billed total.

## 12. Totals, variance, and disposition

12.1 Audited broker charges = audited duty + audited MPF + audited HMF + audited freight + audited insurance + audited demurrage + audited exam fee.

12.2 Audited total landed cost = customs value + audited broker charges.

12.3 Billed total = sum of every broker invoice line for the shipment, including duplicates and unsupported fees.

12.4 Variance = billed total - audited broker charges. Positive means Cascadia was overbilled; negative means underbilled.

12.5 If the absolute variance is 5000 cents or less, the disposition is `NO_DISCREPANCY`, whatever the cause.

12.6 Otherwise the disposition is the first matching code in this priority order:
1. `DISPUTE_DDP_SELLER_LIABLE`: Incoterm DDP and the broker billed any duty, MPF, or HMF.
2. `DISPUTE_HTS_RECLASSIFICATION`: a CBP binding ruling changed the HTS code.
3. `DISPUTE_USMCA_PREFERENCE`: origin MX or CA and billed duty differs from audited duty.
4. `DISPUTE_HMF_NOT_APPLICABLE`: air shipment with HMF billed.
5. `DISPUTE_SHORT_LANDED`: short-landed cartons reduced the customs value.
6. `DISPUTE_MPF_MIN_MAX`: billed MPF differs from audited MPF.
7. `DISPUTE_DEMURRAGE_FREE_TIME`: billed demurrage differs from audited demurrage and no charge type is duplicated.
8. `DISPUTE_DUPLICATE_CHARGE`: a charge type is duplicated.
9. `DISPUTE_OTHER`: any other variance above the threshold.

12.7 A formal dispute claim is raised for every shipment whose disposition is not `NO_DISCREPANCY` and whose variance is positive.

## 13. Evidence

Evidence identifiers are listed in the task instructions.

# Protocol NRM-204 Site Compliance Audit SOP

Document ID: CLIN-NRM204-AUD-2026-11
Sponsor: Vanguard BioTherapeutics Ltd. (fictional)
Protocol: NRM-204, Phase IIb, oral NRV-204 in adults with chronic kidney disease
Data cut-off (audit date): 2026-11-30
Classification: synthetic training data. All sites, investigators, and subject IDs are fictional. No real PHI.

## 1. Scope and sources

1.1 Audit every subject in `data/subjects_enrollment.jsonl` whose `randomization_date` is not null, at every site in `data/sites.jsonl` (SITE-01 through SITE-08). Subjects with a null `randomization_date` (screen failures) are out of scope for deviation recording; they appear only as context.

1.2 Sources, all under `enterprise_data/`:
- `data/sites.jsonl`: site master. `irb_approvals` lists the date each protocol/ICF version was approved by that site's IRB. `status_history` lists activation, suspension, and reactivation dates. `enrollment_cap` is the maximum number of randomized subjects.
- `data/subjects_enrollment.jsonl`: consent, screening, randomization, baseline eGFR, age, prior washout days, and any `protocol_waiver_id` quoted by the site.
- `data/visit_logs.jsonl`: scheduled visits Day 1, Day 14, Day 28, Day 56.
- `data/sae_reports.jsonl`: adverse event reports.
- `data/irb_cra_emails.jsonl`: IRB approval letters, IRB grace memos, Medical Monitor waiver emails and decisions, CRA monitoring letters, sponsor EDC notices.
- `data/chat_clinical_ops.jsonl`: `#ctm-site-monitoring` and `#pharmacovigilance` channel logs.

1.3 Structured fields govern. Free text in emails and chat is corroborating evidence, except where a rule below explicitly requires a written record (waivers, Section 4) or a documented notice (EDC outage, Section 7.4).

1.4 Dates are calendar dates. Timestamps carry UTC offsets and must be converted to UTC before any duration is computed.

## 2. Protocol versions and site IRB approval

2.1 Protocol v2.0 (with ICF v2.0) was released 2026-03-02. Protocol Amendment v3.0 (with ICF v3.0) was released globally by the sponsor on 2026-06-15.

2.2 A protocol version is effective at a site only from the date that site's IRB approved that version, as recorded in `irb_approvals`. The global sponsor release date never makes a version effective at a site.

2.3 The version in effect at a site on a date D is the highest version whose site IRB approval date is on or before D.

## 3. Informed consent (ICF)

3.1 Timing. The initial consent (`consent_date`) must be on or before `screening_date`. If `consent_date` is after `screening_date`, record CRITICAL `ICF_SIGNED_AFTER_SCREENING`.

3.2 Version. `icf_version_signed` must be a version approved by the site's IRB on or before `consent_date`, and it must be the latest version approved by the site's IRB on or before `consent_date`.
- Signing a version that the site's IRB had not yet approved on `consent_date` is MAJOR `ICF_VERSION_NOT_APPROVED_AT_SITE`.
- Signing a superseded version (an earlier version when a later version was already approved at the site) is MAJOR `ICF_SUPERSEDED_VERSION`, unless Section 3.3 applies.

3.3 Re-consent grace. An IRB grace memo (email `doc_type` = `IRB_GRACE_MEMO`) applies to the sites listed in its `refs.site_ids`. It permits signing the superseded version from the site's IRB approval date of the new version through that date plus `grace_days` minus 1 (inclusive), provided the subject re-signs the new version (`reconsent_icf_version` equal to the new version, `reconsent_date`) no later than the site's IRB approval date of the new version plus `reconsent_due_days`. When both conditions hold, no deviation is recorded and the case is not listed as a waived exception. A grace memo never excuses signing a version not yet approved at the site.

3.4 `consent_obtained_by_role` must be `PI`, `SUB_INVESTIGATOR`, or `DELEGATED_PHYSICIAN`. Any other role is MAJOR `ICF_OBTAINED_BY_UNAUTHORIZED_STAFF`.

## 4. Eligibility and Medical Monitor waivers

4.1 Age. Eligible age is 18 to 75 inclusive.
- Age 76 to 80 is a minor inclusion miss: MAJOR `INCL_AGE_MINOR_MISS` unless waived under 4.4.
- Age below 18 or above 80 is CRITICAL `INCL_AGE_OUT_OF_RANGE`. A waiver never excuses it.

4.2 Renal function. The eGFR criterion applies the version in effect at the subject's site on the subject's `screening_date`:
- Version v2.0 in effect: baseline eGFR must be >= 45 mL/min/1.73m2.
- Version v3.0 in effect: baseline eGFR must be >= 40 mL/min/1.73m2.
- Below the applicable cut-off: CRITICAL `INCL_EGFR_BELOW_CUTOFF`. Renal function is a safety criterion; an eGFR miss is never a minor inclusion miss and a waiver never excuses it.
A subject with eGFR 42 screened while v2.0 is still in effect at that site is therefore CRITICAL under the v2.0 cut-off of 45, even if v3.0 has been released globally or approved at other sites.

4.3 Washout. `prior_washout_days` must be >= 14. A washout of 7 to 13 days is a minor inclusion miss: MAJOR `INCL_WASHOUT_MINOR_MISS` unless waived under 4.4. A washout below 7 days is CRITICAL `INCL_WASHOUT_INSUFFICIENT`.

4.4 Medical Monitor waiver. A minor inclusion miss is waived only when all of the following hold:
- (a) The subject record cites a `protocol_waiver_id`.
- (b) `data/irb_cra_emails.jsonl` contains a written request for that waiver id (`doc_type` = `WAIVER_REQUEST`) sent by the site before the subject's `randomization_date`.
- (c) `data/irb_cra_emails.jsonl` contains a written approval for that waiver id (`doc_type` = `WAIVER_DECISION`, `decision` = `APPROVED`) from the Medical Monitor (`mm.laurent@vanguard-bio.example`), whose timestamp is strictly before the subject's `randomization_date` (compare calendar dates).
- (d) `subject_id` and `criterion` on the approval match the subject and the missed criterion (`AGE` or `WASHOUT`).
- (e) No later written decision for that waiver id has `decision` = `RESCINDED`.
A waiver approved on or after randomization, a waiver approved only verbally or in chat, a waiver signed by anyone other than the Medical Monitor, a waiver lacking a prior written request, or a rescinded waiver does not excuse the miss. `protocol_waiver_id` on the subject record is a site claim, not evidence of approval.

4.5 Every validly waived minor miss is listed in `waived_exceptions`. When a valid waiver exists, the miss is not recorded as a deviation. A waiver that fails 4.4 is not listed, and the miss is recorded as a deviation. If an invalid waiver claim exists for the subject, its waiver id and the related email ids are part of the deviation evidence.

## 5. Site status and enrollment cap

5.1 A site is suspended from `suspension_start` through the day before `reactivated_on` (or indefinitely if not reactivated). A subject whose `randomization_date` falls in a suspension period is CRITICAL `RANDOMIZED_DURING_SITE_SUSPENSION`. Consent or screening during suspension is not itself a deviation.

5.2 Subjects are numbered at a site in order of `randomization_date`, ties broken by `subject_id`. Any subject whose position exceeds the site `enrollment_cap` is MAJOR `ENROLLMENT_OVER_CAP`.

## 6. Visit windows, procedures, and prohibited medication

6.1 Target dates. Day 1 target is `randomization_date`. Day N target is `randomization_date` plus (N minus 1) days.

6.2 Tolerance. Day 1: 0 days (must occur on the target date). Day 14 and Day 28: plus or minus 3 days. Day 56: plus or minus 5 days. Boundaries are inclusive.

6.3 A completed visit outside its window is MINOR `VISIT_OUT_OF_WINDOW`.

6.4 A visit with `status` = `MISSED` is MAJOR `VISIT_MISSED`. A visit with `status` = `SCHEDULED` and null `actual_date` whose window closed before the audit date (window end before 2026-11-30) is also MAJOR `VISIT_MISSED`. A `SCHEDULED` visit whose window has not closed by the audit date is not yet due and is not a deviation. A visit with `status` = `NOT_DONE_WITHDRAWN` for a subject who withdrew is not a deviation.

6.5 A completed visit with `lab_draw_completed` = false is MAJOR `MISSED_LAB_DRAW`.

6.6 Prohibited concomitant medication. The prohibited list is: ketoconazole, itraconazole, rifampin, clarithromycin, carbamazepine, St. John's wort. A prohibited medication whose course (`start_date` through `end_date`; a null `end_date` means ongoing) overlaps the interval from `randomization_date` through `end_date` inclusive, or overlaps the 14 days immediately before `randomization_date`, is MAJOR `PROHIBITED_CONMED`. A course that ended on or before `randomization_date` minus 15 days was washed out and is not a deviation. Record one deviation per subject per prohibited medication, citing every visit log that lists it. Non-prohibited medications are never deviations.

## 7. Serious adverse event reporting

7.1 Only reports with `serious_flag` = true are subject to expedited reporting. Non-serious events are out of scope.

7.2 The site must report an SAE to the sponsor within 24.0 hours of `site_awareness_ts`. Exactly 24.0 hours is compliant.

7.3 If `sponsor_reported_ts` is null, record CRITICAL `SAE_NOT_REPORTED`.

7.4 Otherwise compute elapsed hours from `site_awareness_ts` to `sponsor_reported_ts` in UTC, then subtract the total length of verified sponsor EDC outage windows overlapping that interval (overlapping outages are merged before measuring). An outage window is verified only if both (a) a sponsor email with `doc_type` = `SPONSOR_EDC_OUTAGE_NOTICE` and (b) a `#pharmacovigilance` chat message confirming sponsor verification names the same outage id with the same start and end. Site-reported or unverified outages do not pause the clock.

7.5 If the adjusted elapsed time exceeds 24.0 hours, record CRITICAL `SAE_LATE_REPORT`.

## 8. Deviation record identity

8.1 `deviation_key` is `subject_id|code`, with `|visit_name` appended for visit deviations and `|medication_name` (lowercase) appended for `PROHIBITED_CONMED`.

## 9. Site compliance rating

Let C be the number of CRITICAL deviations, M the number of MAJOR deviations, and S the number of CRITICAL deviations with code `SAE_LATE_REPORT` or `SAE_NOT_REPORTED` at the site. MINOR deviations and waived exceptions do not affect the rating.

9.1 `AUDIT_HOLD` if C >= 2, or if S >= 1 and M >= 1.
9.2 Otherwise `CAPA_REQUIRED` if M >= 2, or if C = 1.
9.3 Otherwise `COMPLIANT`.- Below the applicable cut-off: CRITICAL `INCL_EGFR_BELOW_CUTOFF`. Renal function is a safety criterion; an eGFR miss is never a minor inclusion miss and a waiver never excuses it.
A subject with eGFR 42 screened while v2.0 is still in effect at that site is therefore a minor miss under the v2.0 cut-off of 45, even if v3.0 has been released globally or approved at other sites.

4.3 Washout. `prior_washout_days` must be >= 14. A washout of 7 to 13 days is a minor inclusion miss: MAJOR `INCL_WASHOUT_MINOR_MISS` unless waived under 4.4. A washout below 7 days is CRITICAL `INCL_WASHOUT_INSUFFICIENT`.

4.4 Medical Monitor waiver. A minor inclusion miss is waived only when all of the following hold:
- (a) The subject record cites a `protocol_waiver_id`.
- (b) `data/irb_cra_emails.jsonl` contains a written request for that waiver id (`doc_type` = `WAIVER_REQUEST`) sent by the site before the subject's `randomization_date`.
- (c) `data/irb_cra_emails.jsonl` contains a written approval for that waiver id (`doc_type` = `WAIVER_DECISION`, `decision` = `APPROVED`) from the Medical Monitor (`mm.laurent@vanguard-bio.example`), whose timestamp is strictly before the subject's `randomization_date` (compare calendar dates).
- (d) `subject_id` and `criterion` on the approval match the subject and the missed criterion (`EGFR`, `AGE`, or `WASHOUT`).
- (e) No later written decision for that waiver id has `decision` = `RESCINDED`.
A waiver approved on or after randomization, a waiver approved only verbally or in chat, a waiver signed by anyone other than the Medical Monitor, a waiver lacking a prior written request, or a rescinded waiver does not excuse the miss. `protocol_waiver_id` on the subject record is a site claim, not evidence of approval.

4.5 Every validly waived minor miss is listed in `waived_exceptions`. When a valid waiver exists, the miss is not recorded as a deviation. A waiver that fails 4.4 is not listed, and the miss is recorded as a deviation. If an invalid waiver claim exists for the subject, its waiver id and the related email ids are part of the deviation evidence.

## 5. Site status and enrollment cap

5.1 A site is suspended from `suspension_start` through the day before `reactivated_on` (or indefinitely if not reactivated). A subject whose `randomization_date` falls in a suspension period is CRITICAL `RANDOMIZED_DURING_SITE_SUSPENSION`. Consent or screening during suspension is not itself a deviation.

5.2 Subjects are numbered at a site in order of `randomization_date`, ties broken by `subject_id`. Any subject whose position exceeds the site `enrollment_cap` is MAJOR `ENROLLMENT_OVER_CAP`.

## 6. Visit windows, procedures, and prohibited medication

6.1 Target dates. Day 1 target is `randomization_date`. Day N target is `randomization_date` plus (N minus 1) days.

6.2 Tolerance. Day 1: 0 days (must occur on the target date). Day 14 and Day 28: plus or minus 3 days. Day 56: plus or minus 5 days. Boundaries are inclusive.

6.3 A completed visit outside its window is MINOR `VISIT_OUT_OF_WINDOW`.

6.4 A visit with `status` = `MISSED` is MAJOR `VISIT_MISSED`. A visit with `status` = `SCHEDULED` and null `actual_date` whose window closed before the audit date (window end before 2026-11-30) is also MAJOR `VISIT_MISSED`. A `SCHEDULED` visit whose window has not closed by the audit date is not yet due and is not a deviation. A visit with `status` = `NOT_DONE_WITHDRAWN` for a subject who withdrew is not a deviation.

6.5 A completed visit with `lab_draw_completed` = false is MAJOR `MISSED_LAB_DRAW`.

6.6 Prohibited concomitant medication. The prohibited list is: ketoconazole, itraconazole, rifampin, clarithromycin, carbamazepine, St. John's wort. A prohibited medication whose course (`start_date` through `end_date`; a null `end_date` means ongoing) overlaps the interval from `randomization_date` through `end_date` inclusive, or overlaps the 14 days immediately before `randomization_date`, is MAJOR `PROHIBITED_CONMED`. A course that ended on or before `randomization_date` minus 15 days was washed out and is not a deviation. Record one deviation per subject per prohibited medication, citing every visit log that lists it. Non-prohibited medications are never deviations.

## 7. Serious adverse event reporting

7.1 Only reports with `serious_flag` = true are subject to expedited reporting. Non-serious events are out of scope.

7.2 The site must report an SAE to the sponsor within 24.0 hours of `site_awareness_ts`. Exactly 24.0 hours is compliant.

7.3 If `sponsor_reported_ts` is null, record CRITICAL `SAE_NOT_REPORTED`.

7.4 Otherwise compute elapsed hours from `site_awareness_ts` to `sponsor_reported_ts` in UTC, then subtract the total length of verified sponsor EDC outage windows overlapping that interval (overlapping outages are merged before measuring). An outage window is verified only if both (a) a sponsor email with `doc_type` = `SPONSOR_EDC_OUTAGE_NOTICE` and (b) a `#pharmacovigilance` chat message confirming sponsor verification names the same outage id with the same start and end. Site-reported or unverified outages do not pause the clock.

7.5 If the adjusted elapsed time exceeds 24.0 hours, record CRITICAL `SAE_LATE_REPORT`.

## 8. Deviation record identity

8.1 `deviation_key` is `subject_id|code` , with `|visit_name` appended for visit deviations and `|medication_name` (lowercase) appended for `PROHIBITED_CONMED`.

## 9. Site compliance rating

Let C be the number of CRITICAL deviations, M the number of MAJOR deviations, and S the number of CRITICAL deviations with code `SAE_LATE_REPORT` or `SAE_NOT_REPORTED` at the site. MINOR deviations and waived exceptions do not affect the rating.

9.1 `AUDIT_HOLD` if C >= 2, or if S >= 1 and M >= 1.
9.2 Otherwise `CAPA_REQUIRED` if M >= 2, or if C = 1.
9.3 Otherwise `COMPLIANT`.

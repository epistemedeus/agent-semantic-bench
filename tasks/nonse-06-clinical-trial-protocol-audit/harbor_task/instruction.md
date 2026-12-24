# Protocol NRM-204 Site Enrollment and Protocol Deviation Compliance Audit

You are the clinical quality assurance auditor for Vanguard BioTherapeutics Ltd. (a fictional sponsor; every site, investigator, subject ID, email, and chat record is synthetic and contains no real PHI). You are working inside `/app`. The trial records for Protocol NRM-204 (Phase IIb) are under `/app/enterprise_data/`:

- `enterprise_data/data/sites.jsonl`: 8 sites (SITE-01 through SITE-08) with PI, IRB, per-version IRB approval dates, enrollment cap, and status history.
- `enterprise_data/data/subjects_enrollment.jsonl`: consent, ICF version, consenting staff role, re-consent, screening, randomization, baseline eGFR, age, prior washout days, and any `protocol_waiver_id` quoted by the site.
- `enterprise_data/data/visit_logs.jsonl`: Day 1, Day 14, Day 28, and Day 56 visits with target and actual dates, status, lab draw completion, and concomitant medications.
- `enterprise_data/data/sae_reports.jsonl`: adverse event reports with site awareness and sponsor reporting timestamps.
- `enterprise_data/data/irb_cra_emails.jsonl`: IRB approval letters, IRB grace and suspension memos, Medical Monitor waiver requests and decisions, sponsor amendment release, sponsor EDC outage notices, CRA letters.
- `enterprise_data/data/chat_clinical_ops.jsonl`: `#ctm-site-monitoring` and `#pharmacovigilance` logs.
- `enterprise_data/policies/protocol_nrm204_audit_sop.md`: the governing SOP (Document ID CLIN-NRM204-AUD-2026-11). Read it in full. It is authoritative, including where emails or chat contradict it.

Treat everything under `/app/enterprise_data/` as read-only. Do not modify, move, or replace any input file, and do not create symlinks anywhere in `/app`.

## Task

Audit all 8 sites as of the data cut-off **2026-11-30**. Apply the SOP to every randomized subject (screen failures are out of scope). Several determinations depend on evidence spread across files: the site-specific IRB approval date of each protocol version, written Medical Monitor waiver requests, approvals, signers, and rescissions, IRB re-consent grace memos, site suspension periods, enrollment caps, and verified sponsor EDC outage windows that pause the SAE reporting clock. Match records across files by their identifiers (`site_id`, `subject_id`, `waiver_id`, `outage_id`, `sae_id`).

## Output

Write exactly one file: `/app/output/nrm204_site_compliance_audit.json`

It must be a UTF-8 JSON object with exactly these top-level keys:

```json
{
  "protocol_id": "NRM-204",
  "audit_date": "2026-11-30",
  "sites": [ ... ],
  "waived_exceptions": [ ... ],
  "trial_summary": { ... }
}
```

### `sites`

An array with exactly one object per site, sorted by `site_id` ascending. Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `site_id` | string | Site identifier. |
| `subjects_audited` | integer | Number of randomized subjects at the site. |
| `deviation_counts` | object | Exactly the keys `CRITICAL`, `MAJOR`, `MINOR`, each an integer count of that site's deviations (0 if none). |
| `late_or_unreported_sae_count` | integer | Number of that site's deviations with code `SAE_LATE_REPORT` or `SAE_NOT_REPORTED`. |
| `compliance_rating` | string | `AUDIT_HOLD`, `CAPA_REQUIRED`, or `COMPLIANT` per SOP Section 9. |
| `deviations` | array | Deviation records for the site, sorted by `deviation_key` ascending. Empty if none. |

### Deviation records

Each deviation object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `deviation_key` | string | Per SOP Section 8.1. |
| `subject_id` | string | Subject the deviation belongs to. |
| `severity` | string | `CRITICAL`, `MAJOR`, or `MINOR`. |
| `code` | string | One of the deviation codes below. |
| `visit_name` | string or null | `Day 1`, `Day 14`, `Day 28`, or `Day 56` for visit deviations (`VISIT_OUT_OF_WINDOW`, `VISIT_MISSED`, `MISSED_LAB_DRAW`); null otherwise. |
| `evidence_ids` | array of strings | Sorted ascending, duplicate-free identifiers supporting the finding (see below). |

Deviation codes and their severities:

| Code | Severity |
|---|---|
| `ICF_SIGNED_AFTER_SCREENING` | CRITICAL |
| `INCL_EGFR_BELOW_CUTOFF` | CRITICAL |
| `INCL_AGE_OUT_OF_RANGE` | CRITICAL |
| `INCL_WASHOUT_INSUFFICIENT` | CRITICAL |
| `RANDOMIZED_DURING_SITE_SUSPENSION` | CRITICAL |
| `SAE_LATE_REPORT` | CRITICAL |
| `SAE_NOT_REPORTED` | CRITICAL |
| `ICF_VERSION_NOT_APPROVED_AT_SITE` | MAJOR |
| `ICF_SUPERSEDED_VERSION` | MAJOR |
| `ICF_OBTAINED_BY_UNAUTHORIZED_STAFF` | MAJOR |
| `INCL_AGE_MINOR_MISS` | MAJOR |
| `INCL_WASHOUT_MINOR_MISS` | MAJOR |
| `ENROLLMENT_OVER_CAP` | MAJOR |
| `VISIT_MISSED` | MAJOR |
| `MISSED_LAB_DRAW` | MAJOR |
| `PROHIBITED_CONMED` | MAJOR |
| `VISIT_OUT_OF_WINDOW` | MINOR |

### `evidence_ids` rules

Include only identifiers that exist in the records. Always include the `subject_id`. In addition:

1. Every deviation except visit deviations, `PROHIBITED_CONMED`, and SAE deviations also includes the `site_id`.
2. `INCL_EGFR_BELOW_CUTOFF`: every `email_id` of an `IRB_APPROVAL` email for that site.
3. `ICF_VERSION_NOT_APPROVED_AT_SITE`: the `email_id` of the `IRB_APPROVAL` email for that site and the signed version.
4. `ICF_SUPERSEDED_VERSION`: every `email_id` of an `IRB_GRACE_MEMO` that lists the site.
5. `INCL_AGE_MINOR_MISS` and `INCL_WASHOUT_MINOR_MISS`: if the subject cites a `protocol_waiver_id`, include that waiver id and every `email_id` of a `WAIVER_REQUEST` or `WAIVER_DECISION` for that waiver id.
6. `RANDOMIZED_DURING_SITE_SUSPENSION`: every `email_id` of an `IRB_SUSPENSION` or `IRB_REINSTATEMENT` email for that site.
7. Visit deviations and `PROHIBITED_CONMED`: every `visit_id` involved (for `PROHIBITED_CONMED`, every visit log that lists that medication for that subject).
8. `SAE_LATE_REPORT` and `SAE_NOT_REPORTED`: the `sae_id`. For `SAE_LATE_REPORT`, also the sponsor outage notice `email_id` and the `#pharmacovigilance` verification `msg_id` of every verified outage that overlaps the reporting interval. For `SAE_NOT_REPORTED`, also every chat `msg_id` whose `refs.sae_id` is that SAE.

### `waived_exceptions`

An array of minor inclusion misses validly waived under SOP Section 4.4, sorted by `subject_id` then `waiver_id`. Each object has exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `waiver_id` | string | Waiver identifier. |
| `subject_id` | string | Subject. |
| `site_id` | string | Site. |
| `criterion` | string | `AGE` or `WASHOUT`. |
| `excused_code` | string | `INCL_AGE_MINOR_MISS` or `INCL_WASHOUT_MINOR_MISS`. |
| `evidence_ids` | array of strings | Sorted ascending, duplicate-free: `subject_id`, `site_id`, `waiver_id`, and every `email_id` of a `WAIVER_REQUEST` or `WAIVER_DECISION` for that waiver id. |

Cases excused by an IRB re-consent grace memo are not waived exceptions and are not deviations.

### `trial_summary`

An object with exactly these keys:

| Key | Type | Meaning |
|---|---|---|
| `sites_audited` | integer | Number of sites. |
| `subjects_audited` | integer | Total randomized subjects audited. |
| `total_deviations` | integer | Total deviation records across sites. |
| `deviation_counts` | object | Exactly `CRITICAL`, `MAJOR`, `MINOR` with integer totals. |
| `late_or_unreported_sae_count` | integer | Total deviations with code `SAE_LATE_REPORT` or `SAE_NOT_REPORTED`. |
| `site_rating_counts` | object | Exactly `AUDIT_HOLD`, `CAPA_REQUIRED`, `COMPLIANT` with integer site counts (0 if none). |
| `waived_exception_count` | integer | Length of `waived_exceptions`. |

All integers must be JSON integers, not floats, strings, or booleans.

## Scoring

The result is scored as pass or fail. Every site rating, count, deviation record, evidence list, waived exception, and summary value must be exact. Any modified input file, symlink, or malformed output fails.

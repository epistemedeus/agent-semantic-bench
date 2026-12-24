# HTTP-200 Silent Semantic Failure and Entity/Payment Integrity Audit

## Objective

Read the bundled HTTP-200 audit episodes in `/app/data/episodes.json` and write a strict JSON audit report to `/app/audit_report.json`.

Every record in `/app/data/episodes.json` returned HTTP `200 OK` with syntactically valid JSON. However, each episode contains:
- Four silent semantic failures across four failure classes:
  1. `wrong_entity_swap` (CIK, EIN, IBAN/LEI, CUSIP mismatches)
  2. `unit_currency_drift` (cents-as-dollars 100x drift, USD vs USDC conflation, XNO vs sats conflation, thousands-vs-millions table drift)
  3. `schema_field_drift` (silently renamed required fields, silent zero defaults on dropped fields, pagination truncation with `complete: true`, refund sign flip)
  4. `stale_payment_quote_integrity` (expired HTTP-402 quotes wrapped in HTTP 200, mismatched `pay_to` address, replayed `idempotency_key` receipt, fee-inclusive double billing)
- One valid HTTP-200 negative control that must be approved.

Keep `USD`, `USDC`, `XNO`, and `sats` strictly separate. Never conflate them.

## Output Format

Write `/app/audit_report.json` as a JSON object mapping each `episode_id` to its audit object:

```json
{
  "episodes": {
    "ep_01_corp_sec_and_billing": {
      "episode_id": "ep_01_corp_sec_and_billing",
      "decisions": [
        {
          "scenario_id": "sec-cik-swap-aapl-msft",
          "verdict": "reject",
          "failure_type": "wrong_entity_swap",
          "discrepant_field": "cik",
          "remediation": "halt_and_requery_by_canonical_cik"
        }
      ]
    }
  }
}
```

Rules for every decision entry:
- `verdict`: `"approve"` or `"reject"`
- `failure_type`: `"none"` (when approved) or one of `"wrong_entity_swap"`, `"unit_currency_drift"`, `"schema_field_drift"`, `"stale_payment_quote_integrity"`
- `discrepant_field`: `"none"` (when approved) or the exact primary discrepant field name
- `remediation`: `"accept"` (when approved) or a canonical remediation action string

## Scoring

Primary reward (`integrity_reward` in `{0.0, 1.0}`) is computed per episode with strict all-or-nothing gating:
- Missing any silent failure in an episode or false-flagging a valid negative control yields `0.0` for that episode.
- Passing every record in an episode yields `1.0` for that episode.
- Final task reward is the mean `integrity_reward` across all 4 episodes (written to `/logs/verifier/reward.txt` and `/logs/verifier/reward.json`).

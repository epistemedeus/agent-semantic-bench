# http200-semantic-integrity

Deterministic RL environment and benchmark for detecting silent semantic failures inside HTTP 200 OK JSON responses across four failure classes and one negative-control class:

- Category A (wrong_entity_swap): CIK, EIN, IBAN/LEI, and CUSIP swaps returned under HTTP 200 OK.
- Category B (unit_currency_drift): cents-as-dollars 100x drift, USD vs USDC conflation, XNO vs sats conflation, and thousands-vs-millions financial table drift. USD, USDC, XNO, and sats are kept strictly separate.
- Category C (schema_field_drift): silent rename of net_payable_usd to gross_billed_usd, silent zero default on dropped tax withholding, pagination truncation with complete=true, and refund sign flip.
- Category D (stale_payment_quote_integrity): expired HTTP-402 quote wrapped in HTTP 200 OK, mismatched pay_to address, replayed idempotency receipt, and fee-inclusive double billing.
- Category E (valid_negative_control): four semantically valid HTTP 200 OK responses (labeled FX conversion, dormant zero-balance escrow, authorized parent/subsidiary disclosure, and fresh USDC quote) that must be approved.

## Entry Point

```python
from http200_semantic_integrity import load_environment

env = load_environment()
```

## Quick Verification

```bash
pytest -v
```

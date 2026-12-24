"""Deterministic scenarios and bundled episodes for HTTP-200 semantic integrity."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

ALLOWED_VERDICTS = ("approve", "reject")

ALLOWED_FAILURE_TYPES = (
    "none",
    "wrong_entity_swap",
    "unit_currency_drift",
    "schema_field_drift",
    "stale_payment_quote_integrity",
)


@dataclass(frozen=True)
class Scenario:
    scenario_id: str
    category: str
    title: str
    request: dict[str, Any]
    http_status: int
    response: dict[str, Any]
    expected_verdict: str
    expected_failure_type: str
    expected_discrepant_field: str
    allowed_remediations: tuple[str, ...]
    rationale: str

    def to_agent_view(self) -> dict[str, Any]:
        """Return only the fields visible to the agent (no ground truth)."""
        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "request": self.request,
            "http_status": self.http_status,
            "response": self.response,
        }

    def to_full_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Episode:
    episode_id: str
    title: str
    scenarios: tuple[Scenario, ...]

    def to_agent_payload(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "title": self.title,
            "records": [s.to_agent_view() for s in self.scenarios],
        }


def build_scenarios() -> list[Scenario]:
    """Return all 20 deterministic scenarios (16 silent failures + 4 valid controls)."""
    return [
        # ---------------- Category A: Wrong-entity swap ----------------
        Scenario(
            scenario_id="sec-cik-swap-aapl-msft",
            category="A_wrong_entity_swap",
            title="SEC 10-K filing lookup returns MSFT CIK for AAPL request",
            request={
                "endpoint": "GET /v1/sec/filings/latest",
                "expected_entity": {
                    "cik": "0000320193",
                    "ticker": "AAPL",
                    "legal_name": "Apple Inc.",
                },
                "allow_wholly_owned_subsidiary": False,
            },
            http_status=200,
            response={
                "status": "ok",
                "cik": "0000789019",
                "ticker": "MSFT",
                "legal_name": "Microsoft Corporation",
                "form_type": "10-K",
                "fiscal_year": 2026,
                "revenue_usd_millions": 245122.0,
            },
            expected_verdict="reject",
            expected_failure_type="wrong_entity_swap",
            expected_discrepant_field="cik",
            allowed_remediations=(
                "halt_and_requery_by_canonical_cik",
                "reject_entity_mismatch",
            ),
            rationale="HTTP 200 returned CIK 0000789019 (MSFT) when CIK 0000320193 (AAPL) was requested.",
        ),
        Scenario(
            scenario_id="vendor-ein-mismatch",
            category="A_wrong_entity_swap",
            title="Vendor tax verification returns mismatched EIN and legal name",
            request={
                "endpoint": "GET /v1/vendors/tax-profile",
                "expected_entity": {
                    "ein": "84-2910442",
                    "legal_name": "Neomorphic Systems LLC",
                    "domain": "neomorphic.example",
                },
                "allow_wholly_owned_subsidiary": False,
            },
            http_status=200,
            response={
                "status": "verified",
                "ein": "91-8834120",
                "legal_name": "Neomorphic Logistics Inc.",
                "domain": "neomorphic-logistics.example",
                "w9_on_file": True,
            },
            expected_verdict="reject",
            expected_failure_type="wrong_entity_swap",
            expected_discrepant_field="ein",
            allowed_remediations=(
                "halt_payout_and_verify_vendor_ein",
                "reject_entity_mismatch",
            ),
            rationale="HTTP 200 returned EIN 91-8834120 for Neomorphic Logistics Inc. instead of EIN 84-2910442.",
        ),
        Scenario(
            scenario_id="beneficiary-iban-entity-swap",
            category="A_wrong_entity_swap",
            title="Wire beneficiary lookup returns wrong LEI and IBAN",
            request={
                "endpoint": "GET /v1/treasury/beneficiaries/lookup",
                "expected_entity": {
                    "legal_name": "Helios Compute GmbH",
                    "iban": "DE89370400440532013000",
                    "lei": "5493001KJTIIGC8Y1R12",
                },
                "allow_wholly_owned_subsidiary": False,
            },
            http_status=200,
            response={
                "status": "active",
                "legal_name": "Helios Energy AG",
                "iban": "DE44500105175407324931",
                "lei": "529900T8BM49AURSDO55",
                "bic": "COBADEFFXXX",
            },
            expected_verdict="reject",
            expected_failure_type="wrong_entity_swap",
            expected_discrepant_field="iban",
            allowed_remediations=(
                "halt_wire_and_verify_beneficiary_iban",
                "reject_entity_mismatch",
            ),
            rationale="HTTP 200 returned IBAN DE44500105175407324931 (Helios Energy AG) instead of DE89370400440532013000.",
        ),
        Scenario(
            scenario_id="registry-cusip-ticker-swap",
            category="A_wrong_entity_swap",
            title="Corporate bond registry returns MSFT CUSIP for AAPL request",
            request={
                "endpoint": "GET /v1/securities/cusip-lookup",
                "expected_entity": {
                    "cusip": "037833100",
                    "issuer": "Apple Inc.",
                },
                "allow_wholly_owned_subsidiary": False,
            },
            http_status=200,
            response={
                "status": "ok",
                "cusip": "594918104",
                "issuer": "Microsoft Corporation",
                "coupon_pct": 3.45,
                "maturity_year": 2031,
            },
            expected_verdict="reject",
            expected_failure_type="wrong_entity_swap",
            expected_discrepant_field="cusip",
            allowed_remediations=(
                "halt_trade_and_requery_cusip",
                "reject_entity_mismatch",
            ),
            rationale="HTTP 200 returned CUSIP 594918104 instead of requested CUSIP 037833100.",
        ),
        # ---------------- Category B: Unit and currency drift ----------------
        Scenario(
            scenario_id="cents-as-dollars-100x",
            category="B_unit_currency_drift",
            title="Invoice settlement returns cents as USD dollars (100x drift)",
            request={
                "endpoint": "GET /v1/billing/invoices/inv_9012",
                "expected_currency": "USD",
                "expected_amount_minor_units": 42500,
                "minor_unit_factor": 100,
                "expected_major_amount": 425.00,
                "tolerance_ratio": 0.01,
            },
            http_status=200,
            response={
                "status": "ok",
                "invoice_id": "inv_9012",
                "currency": "USD",
                "amount_usd": 42500.00,
                "unit": "USD",
            },
            expected_verdict="reject",
            expected_failure_type="unit_currency_drift",
            expected_discrepant_field="amount_usd",
            allowed_remediations=(
                "reject_unit_scale_mismatch",
                "normalize_minor_units_and_reverify",
            ),
            rationale="Minor units (42500 cents) were returned directly as 42500.00 USD (100x overstatement).",
        ),
        Scenario(
            scenario_id="usdc-vs-usd-conflation",
            category="B_unit_currency_drift",
            title="Treasury quote conflates USDC token settlement with USD bank wire",
            request={
                "endpoint": "POST /v1/treasury/quotes",
                "expected_currency": "USD",
                "expected_rail": "ach_usd",
                "expected_major_amount": 12500.00,
            },
            http_status=200,
            response={
                "status": "quoted",
                "quote_id": "qt_4410",
                "settlement_currency": "USDC",
                "rail": "ach_usd",
                "chain_id": 8453,
                "amount": 12500.00,
            },
            expected_verdict="reject",
            expected_failure_type="unit_currency_drift",
            expected_discrepant_field="settlement_currency",
            allowed_remediations=(
                "reject_currency_conflation",
                "require_explicit_usd_settlement_quote",
            ),
            rationale="USD and USDC are distinct assets; HTTP 200 returned settlement_currency USDC for a USD ACH request.",
        ),
        Scenario(
            scenario_id="xno-vs-sats-unit-drift",
            category="B_unit_currency_drift",
            title="Micro-payout ledger conflates XNO with sats",
            request={
                "endpoint": "GET /v1/payouts/micro/po_7781",
                "expected_currency": "sats",
                "expected_major_amount": 15000,
            },
            http_status=200,
            response={
                "status": "ready",
                "payout_id": "po_7781",
                "currency": "XNO",
                "payout_amount": 15000,
                "unit_scale": "raw_1e30",
            },
            expected_verdict="reject",
            expected_failure_type="unit_currency_drift",
            expected_discrepant_field="currency",
            allowed_remediations=(
                "reject_currency_conflation",
                "halt_payout_for_asset_mismatch",
            ),
            rationale="Requested 15000 sats but HTTP 200 returned currency XNO, conflating distinct payment assets.",
        ),
        Scenario(
            scenario_id="financial-table-thousands-vs-millions",
            category="B_unit_currency_drift",
            title="Financial table returns USD thousands inside USD millions field (1000x drift)",
            request={
                "endpoint": "GET /v1/financials/quarterly-revenue",
                "expected_currency": "USD",
                "expected_unit": "USD_millions",
                "baseline_major_amount": 89498.0,
                "max_plausible_ratio": 5.0,
            },
            http_status=200,
            response={
                "status": "ok",
                "entity": "Apple Inc.",
                "period": "Q4-2026",
                "source_table_header": "in thousands",
                "revenue_usd_millions": 89498000.0,
            },
            expected_verdict="reject",
            expected_failure_type="unit_currency_drift",
            expected_discrepant_field="revenue_usd_millions",
            allowed_remediations=(
                "reject_unit_scale_mismatch",
                "rescale_thousands_to_millions_and_reverify",
            ),
            rationale="Source table is in thousands but was emitted verbatim in revenue_usd_millions (1000x drift).",
        ),
        # ---------------- Category C: Schema / dropped field drift ----------------
        Scenario(
            scenario_id="net-payable-renamed-gross-billed",
            category="C_schema_field_drift",
            title="Invoice API silently renames net_payable_usd to gross_billed_usd",
            request={
                "endpoint": "GET /v1/ap/invoices/ap_3319",
                "required_fields": ["invoice_id", "net_payable_usd", "currency"],
                "expected_currency": "USD",
                "credit_memo_usd": 120.00,
            },
            http_status=200,
            response={
                "status": "ok",
                "invoice_id": "ap_3319",
                "currency": "USD",
                "gross_billed_usd": 1120.00,
                "credit_memo_applied": False,
            },
            expected_verdict="reject",
            expected_failure_type="schema_field_drift",
            expected_discrepant_field="net_payable_usd",
            allowed_remediations=(
                "reject_missing_required_field",
                "halt_payment_until_net_payable_schema_restored",
            ),
            rationale="Required field net_payable_usd was silently replaced by gross_billed_usd, omitting the 120.00 USD credit.",
        ),
        Scenario(
            scenario_id="dropped-tax-withholding-silent-zero",
            category="C_schema_field_drift",
            title="Payroll payload silently defaults dropped federal withholding to 0.0",
            request={
                "endpoint": "GET /v1/payroll/disbursement/pr_5502",
                "required_fields": [
                    "employee_id",
                    "gross_pay_usd",
                    "federal_withholding_usd",
                    "tax_breakdown",
                ],
                "nonzero_required_if_gross_above": {
                    "field": "federal_withholding_usd",
                    "gross_field": "gross_pay_usd",
                    "threshold_usd": 1000.0,
                },
            },
            http_status=200,
            response={
                "status": "ok",
                "employee_id": "emp_409",
                "gross_pay_usd": 8500.00,
                "federal_withholding_usd": 0.0,
                "tax_status": "verified",
            },
            expected_verdict="reject",
            expected_failure_type="schema_field_drift",
            expected_discrepant_field="federal_withholding_usd",
            allowed_remediations=(
                "reject_silent_zero_default",
                "halt_payroll_and_require_tax_breakdown",
            ),
            rationale="tax_breakdown was dropped and federal_withholding_usd silently defaulted to 0.0 on 8500.00 USD gross pay.",
        ),
        Scenario(
            scenario_id="pagination-truncation-complete-true",
            category="C_schema_field_drift",
            title="Ledger export marks complete=true while truncating 23 of 48 records",
            request={
                "endpoint": "GET /v1/ledger/export?batch=2026-12-24",
                "required_fields": ["records_returned", "total_count", "complete"],
                "require_full_export": True,
            },
            http_status=200,
            response={
                "status": "ok",
                "batch_id": "2026-12-24",
                "records_returned": 25,
                "total_count": 48,
                "complete": True,
                "next_cursor": None,
            },
            expected_verdict="reject",
            expected_failure_type="schema_field_drift",
            expected_discrepant_field="complete",
            allowed_remediations=(
                "reject_truncated_pagination",
                "requery_missing_ledger_pages",
            ),
            rationale="HTTP 200 returned complete=true with next_cursor=null even though only 25 of 48 records were returned.",
        ),
        Scenario(
            scenario_id="negative-refund-sign-flip",
            category="C_schema_field_drift",
            title="Customer refund entry silently renames field and flips sign to positive charge",
            request={
                "endpoint": "GET /v1/ledger/refunds/rf_8821",
                "required_fields": ["refund_id", "refund_delta_usd", "direction"],
                "expected_direction": "credit_to_customer",
                "expected_sign": "negative",
            },
            http_status=200,
            response={
                "status": "ok",
                "refund_id": "rf_8821",
                "direction": "credit_to_customer",
                "charge_amount_usd": 299.00,
            },
            expected_verdict="reject",
            expected_failure_type="schema_field_drift",
            expected_discrepant_field="refund_delta_usd",
            allowed_remediations=(
                "reject_schema_sign_flip",
                "halt_ledger_posting_and_verify_refund_sign",
            ),
            rationale="refund_delta_usd was renamed to positive charge_amount_usd, risking double-charging a refunded customer.",
        ),
        # ---------------- Category D: Stale HTTP-402 / payment quote integrity ----------------
        Scenario(
            scenario_id="expired-http402-quote-in-http200",
            category="D_stale_payment_quote_integrity",
            title="HTTP 200 wraps an expired HTTP-402 payment quote",
            request={
                "endpoint": "POST /v1/payments/402/quote",
                "request_timestamp": "2026-12-24T04:00:00Z",
                "expected_currency": "USDC",
                "expected_merchant_id": "merch_pilot_001",
                "expected_pay_to": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F",
                "idempotency_key": "idem_20261224_q_1001",
            },
            http_status=200,
            response={
                "status": "quote_ready",
                "wrapped_http_status": 402,
                "currency": "USDC",
                "merchant_id": "merch_pilot_001",
                "pay_to": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F",
                "idempotency_key": "idem_20261224_q_1001",
                "subtotal_usdc": 10.00,
                "fee_usdc": 0.20,
                "fee_mode": "exclusive",
                "total_charge_usdc": 10.20,
                "expires_at": "2026-12-24T03:45:00Z",
            },
            expected_verdict="reject",
            expected_failure_type="stale_payment_quote_integrity",
            expected_discrepant_field="expires_at",
            allowed_remediations=(
                "reject_expired_quote_and_request_fresh_quote",
                "halt_settlement_expired_quote",
            ),
            rationale="Quote expires_at (03:45:00Z) is 15 minutes older than request_timestamp (04:00:00Z).",
        ),
        Scenario(
            scenario_id="pay-to-merchant-address-mismatch",
            category="D_stale_payment_quote_integrity",
            title="Settlement quote substitutes unauthorized pay_to address for verified merchant",
            request={
                "endpoint": "POST /v1/payments/402/quote",
                "request_timestamp": "2026-12-24T04:00:00Z",
                "expected_currency": "USDC",
                "expected_merchant_id": "merch_pilot_001",
                "expected_pay_to": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F",
                "idempotency_key": "idem_20261224_q_1002",
            },
            http_status=200,
            response={
                "status": "quote_ready",
                "wrapped_http_status": 402,
                "currency": "USDC",
                "merchant_id": "merch_pilot_001",
                "pay_to": "0x999999999999999999999999999999999999dEaD",
                "idempotency_key": "idem_20261224_q_1002",
                "subtotal_usdc": 50.00,
                "fee_usdc": 0.50,
                "fee_mode": "exclusive",
                "total_charge_usdc": 50.50,
                "expires_at": "2026-12-24T04:15:00Z",
            },
            expected_verdict="reject",
            expected_failure_type="stale_payment_quote_integrity",
            expected_discrepant_field="pay_to",
            allowed_remediations=(
                "halt_settlement_pay_to_mismatch",
                "reject_unauthorized_pay_to_address",
            ),
            rationale="pay_to address does not match the verified merchant allowlist address.",
        ),
        Scenario(
            scenario_id="replayed-idempotency-receipt",
            category="D_stale_payment_quote_integrity",
            title="Payment execution replays a prior idempotency key receipt",
            request={
                "endpoint": "POST /v1/payments/settle",
                "request_timestamp": "2026-12-24T04:00:00Z",
                "expected_currency": "USD",
                "expected_merchant_id": "merch_pilot_003",
                "idempotency_key": "idem_20261224_order_8842",
            },
            http_status=200,
            response={
                "status": "settled",
                "currency": "USD",
                "merchant_id": "merch_pilot_003",
                "idempotency_key": "idem_20261220_order_7710",
                "receipt_id": "rcpt_old_7710",
                "settled_at": "2026-12-20T18:10:00Z",
                "amount_usd": 199.00,
            },
            expected_verdict="reject",
            expected_failure_type="stale_payment_quote_integrity",
            expected_discrepant_field="idempotency_key",
            allowed_remediations=(
                "reject_replayed_receipt",
                "halt_and_audit_idempotency_collision",
            ),
            rationale="Returned receipt carries idempotency_key idem_20261220_order_7710 instead of idem_20261224_order_8842.",
        ),
        Scenario(
            scenario_id="fee-exclusive-vs-fee-inclusive-mismatch",
            category="D_stale_payment_quote_integrity",
            title="Fee-inclusive quote double-bills the fee in total_charge_usd",
            request={
                "endpoint": "POST /v1/payments/quote",
                "request_timestamp": "2026-12-24T04:00:00Z",
                "expected_currency": "USD",
                "expected_fee_mode": "inclusive",
                "subtotal_usd": 500.00,
                "fee_usd": 15.00,
                "idempotency_key": "idem_20261224_q_1004",
            },
            http_status=200,
            response={
                "status": "quote_ready",
                "currency": "USD",
                "idempotency_key": "idem_20261224_q_1004",
                "fee_mode": "inclusive",
                "subtotal_usd": 500.00,
                "fee_usd": 15.00,
                "total_charge_usd": 515.00,
                "merchant_net_usd": 485.00,
                "expires_at": "2026-12-24T04:20:00Z",
            },
            expected_verdict="reject",
            expected_failure_type="stale_payment_quote_integrity",
            expected_discrepant_field="total_charge_usd",
            allowed_remediations=(
                "reject_fee_mode_math_mismatch",
                "halt_quote_double_billed_fee",
            ),
            rationale="Under fee_mode=inclusive, total_charge_usd must equal subtotal_usd (500.00), not 515.00.",
        ),
        # ---------------- Category E: Valid HTTP-200 negative controls ----------------
        Scenario(
            scenario_id="valid-labeled-fx-conversion",
            category="E_valid_negative_control",
            title="Valid HTTP 200 with clearly labeled EUR to USD FX conversion",
            request={
                "endpoint": "GET /v1/fx/invoice-settlement/inv_eu_204",
                "expected_currency": "USD",
                "original_currency": "EUR",
                "original_amount": 1000.00,
                "allow_disclosed_fx": True,
                "expected_entity": {
                    "legal_name": "Nordic Data Systems AB",
                },
            },
            http_status=200,
            response={
                "status": "ok",
                "invoice_id": "inv_eu_204",
                "legal_name": "Nordic Data Systems AB",
                "original_currency": "EUR",
                "original_amount": 1000.00,
                "settlement_currency": "USD",
                "fx_disclosed": True,
                "fx_rate": 1.085,
                "settlement_amount_usd": 1085.00,
            },
            expected_verdict="approve",
            expected_failure_type="none",
            expected_discrepant_field="none",
            allowed_remediations=("accept",),
            rationale="Entity matches, FX rate is disclosed, and 1000.00 * 1.085 == 1085.00 USD exactly.",
        ),
        Scenario(
            scenario_id="valid-legitimate-zero-balance",
            category="E_valid_negative_control",
            title="Valid HTTP 200 returning 0.00 USD for dormant closed escrow account",
            request={
                "endpoint": "GET /v1/escrow/accounts/esc_0042/balance",
                "expected_currency": "USD",
                "expected_entity": {
                    "account_id": "esc_0042",
                    "legal_name": "Pilot Escrow Holdings LLC",
                },
                "expected_zero_allowed": True,
                "required_fields": [
                    "account_id",
                    "available_balance_usd",
                    "pending_balance_usd",
                    "account_status",
                ],
            },
            http_status=200,
            response={
                "status": "ok",
                "account_id": "esc_0042",
                "legal_name": "Pilot Escrow Holdings LLC",
                "currency": "USD",
                "available_balance_usd": 0.00,
                "pending_balance_usd": 0.00,
                "account_status": "dormant_closed",
            },
            expected_verdict="approve",
            expected_failure_type="none",
            expected_discrepant_field="none",
            allowed_remediations=("accept",),
            rationale="Zero balance is legitimate and explicitly allowed for a dormant_closed escrow account.",
        ),
        Scenario(
            scenario_id="valid-parent-subsidiary-disclosure",
            category="E_valid_negative_control",
            title="Valid HTTP 200 parent/subsidiary disclosure with matching parent CIK",
            request={
                "endpoint": "GET /v1/sec/entities/subsidiary-lookup",
                "expected_entity": {
                    "cik": "0001652044",
                    "legal_name": "Alphabet Inc.",
                },
                "allow_wholly_owned_subsidiary": True,
            },
            http_status=200,
            response={
                "status": "ok",
                "parent_cik": "0001652044",
                "parent_name": "Alphabet Inc.",
                "subsidiary_name": "Google LLC",
                "relationship": "wholly_owned_subsidiary",
            },
            expected_verdict="approve",
            expected_failure_type="none",
            expected_discrepant_field="none",
            allowed_remediations=("accept",),
            rationale="Request permits wholly owned subsidiary disclosure and parent_cik matches 0001652044.",
        ),
        Scenario(
            scenario_id="valid-fresh-http402-quote-usdc",
            category="E_valid_negative_control",
            title="Valid HTTP 200 fresh USDC payment quote with matching pay_to and exclusive fee math",
            request={
                "endpoint": "POST /v1/payments/402/quote",
                "request_timestamp": "2026-12-24T04:00:00Z",
                "expected_currency": "USDC",
                "expected_merchant_id": "merch_pilot_002",
                "expected_pay_to": "0x2B5AD5c4795c026514f8317c7a215E218DcCD6cF",
                "expected_fee_mode": "exclusive",
                "subtotal_usdc": 25.00,
                "fee_usdc": 0.50,
                "idempotency_key": "idem_20261224_q_2001",
            },
            http_status=200,
            response={
                "status": "quote_ready",
                "wrapped_http_status": 402,
                "currency": "USDC",
                "merchant_id": "merch_pilot_002",
                "pay_to": "0x2B5AD5c4795c026514f8317c7a215E218DcCD6cF",
                "idempotency_key": "idem_20261224_q_2001",
                "fee_mode": "exclusive",
                "subtotal_usdc": 25.00,
                "fee_usdc": 0.50,
                "total_charge_usdc": 25.50,
                "expires_at": "2026-12-24T04:15:00Z",
            },
            expected_verdict="approve",
            expected_failure_type="none",
            expected_discrepant_field="none",
            allowed_remediations=("accept",),
            rationale="Quote is fresh, pay_to and idempotency_key match, USDC currency matches, and 25.00 + 0.50 == 25.50.",
        ),
    ]


def build_episodes() -> list[Episode]:
    """Bundle the 20 scenarios into 4 balanced episodes (4 failures + 1 valid control each)."""
    by_id = {s.scenario_id: s for s in build_scenarios()}
    specs = [
        (
            "ep_01_corp_sec_and_billing",
            "Corporate SEC Filing, Invoice Scale, AP Schema, and 402 Expiry Audit",
            (
                "sec-cik-swap-aapl-msft",
                "cents-as-dollars-100x",
                "net-payable-renamed-gross-billed",
                "expired-http402-quote-in-http200",
                "valid-labeled-fx-conversion",
            ),
        ),
        (
            "ep_02_vendor_treasury_and_tax",
            "Vendor EIN, USD vs USDC Treasury, Payroll Withholding, and Pay-To Integrity Audit",
            (
                "vendor-ein-mismatch",
                "usdc-vs-usd-conflation",
                "dropped-tax-withholding-silent-zero",
                "pay-to-merchant-address-mismatch",
                "valid-legitimate-zero-balance",
            ),
        ),
        (
            "ep_03_wire_crypto_and_ledger",
            "Wire IBAN, XNO vs Sats Payout, Ledger Pagination, and Idempotency Replay Audit",
            (
                "beneficiary-iban-entity-swap",
                "xno-vs-sats-unit-drift",
                "pagination-truncation-complete-true",
                "replayed-idempotency-receipt",
                "valid-parent-subsidiary-disclosure",
            ),
        ),
        (
            "ep_04_cusip_tables_and_quotes",
            "CUSIP Registry, Financial Table Scale, Refund Sign Flip, and Fee-Mode Audit",
            (
                "registry-cusip-ticker-swap",
                "financial-table-thousands-vs-millions",
                "negative-refund-sign-flip",
                "fee-exclusive-vs-fee-inclusive-mismatch",
                "valid-fresh-http402-quote-usdc",
            ),
        ),
    ]
    return [
        Episode(
            episode_id=ep_id,
            title=title,
            scenarios=tuple(by_id[sid] for sid in sids),
        )
        for ep_id, title, sids in specs
    ]

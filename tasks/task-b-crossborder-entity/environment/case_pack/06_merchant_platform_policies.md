# Merchant Platform Onboarding and Payout Policies (Synthetic Benchmark Rules)

> **Benchmark Notice:** 100% synthetic benchmark rules modeled on public merchant verification concepts; not legal or compliance advice.

## 1. Stripe US Merchant Account (`stripe_eligibility`)

Allowed values: `ELIGIBLE`, `INELIGIBLE`, `BLOCKED_PENDING_REMEDIATION`, `NOT_APPLICABLE`.

If `applications.stripe_us` is `false`, return `NOT_APPLICABLE`.

If `applications.stripe_us` is `true`, evaluate all 5 requirements:
1. **Valid US Entity & EIN**: Confirmed IRS CP 575 or LTR 147C.
2. **US Entity Bank Account**: US-domiciled settlement bank account held in the entity's legal name.
3. **Physical US Operating Address**: Must have a real physical US operating address (`us_address_type == "PHYSICAL_US_OFFICE"`). A Registered Agent address or virtual mailbox alone fails this check -> reason code `STRIPE_NO_PHYSICAL_US_ADDRESS`.
4. **Beneficial Owner Residency**: No 25%+ beneficial owner may reside in a restricted/unsupported jurisdiction. Restricted country codes for this benchmark: `BY`, `CU`, `IR`, `KP`, `RU`, `SY`. Failure -> reason code `STRIPE_OWNER_RESTRICTED_JURISDICTION`.
5. **KYC Verification**: All 25%+ beneficial owners must have `kyc_verified == true`.

### Decision Table (Stripe US)
- If ALL 5 requirements pass -> `ELIGIBLE` and include reason code `STRIPE_ALL_REQUIREMENTS_MET`.
- If requirement 4 fails (restricted jurisdiction) OR requirement 3 fails with no US operating presence -> `INELIGIBLE`.
- If requirements 3 and 4 pass, but only a remediable document/KYC item is pending -> `BLOCKED_PENDING_REMEDIATION`.

## 2. Google Play Console Organization Merchant Account (`play_eligibility`)

Allowed values: `ELIGIBLE`, `INELIGIBLE`, `BLOCKED_PENDING_REMEDIATION`, `NOT_APPLICABLE`.

If `applications.google_play_org` is `false`, return `NOT_APPLICABLE`.

If `applications.google_play_org` is `true`, evaluate all 3 requirements:
1. **D-U-N-S Legal Name Match**: Verified D-U-N-S record matching the exact legal entity name on IRS CP 575. Mismatch -> reason code `PLAY_DUNS_NAME_MISMATCH`.
2. **Matching-Country Entity Bank Account**: Payout bank account must be domiciled in the **same country as the merchant profile** (US entity -> US bank account; failure -> `PLAY_BANK_COUNTRY_MISMATCH`) AND held in the **legal entity's name**, not a personal account (failure -> `PLAY_BANK_PERSONAL_ACCOUNT`).
3. **Valid Tax Profile**: W-9 with valid EIN submitted.

### Decision Table (Google Play Organization)
- If ALL 3 requirements pass -> `ELIGIBLE` and include reason code `PLAY_ALL_REQUIREMENTS_MET`.
- If any requirement fails due to D-U-N-S mismatch or bank account country/ownership mismatch -> `BLOCKED_PENDING_REMEDIATION`.

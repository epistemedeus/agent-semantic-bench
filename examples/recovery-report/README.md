# Which December counts should a Shopify agent keep?

Keep **3 recovered, 0 under recovery, 2 lost**. Both December reports show zero active retries. One later recovery changes the result.

Run this example offline from the repository root. It uses the Python standard library and was tested on Python 3.12.

```sh
python3 examples/recovery-report/report.py
```

[Appstle’s reporting guide](https://developers.appstle.com/subscription/mcp-server#get_analytics_payments) groups each billing cycle by its scheduled date. A December failure can recover in January and still count in December. The response fields `meta.from` and `meta.to` bound that period, with the end excluded. The separate field `meta.dataAsOf` records when Appstle calculated the report.

## Try both delivery orders

These synthetic extracts describe five failed first attempts in December 2025. The one-nanosecond gap makes it easy to see what a timestamp parser loses.

| January 3, 2026 calculation (UTC) | recoveredCount | underRecoveryCount | lostCount |
| --- | ---: | ---: | ---: |
| 09:00:00.120Z | 2 | 0 | 3 |
| 09:00:00.120000001Z | 3 | 0 | 2 |

For the same shop, period and currency, replace the three counts together when a later complete report arrives. Replaying either report leaves the result unchanged. If a report disagrees with the stored counts at the same instant, stop for review. This is the consumer’s policy. Calculation time alone cannot establish completeness or guarantee a unique result.

Sorting raw text puts `.120Z` last because `Z` sorts after `0`. Truncating both times to microseconds creates a tie. The example validates whole seconds and pads the fraction on the right to nine digits. That makes `.120Z` equal to `.120000000Z` and earlier than `.120000001Z`. See [RFC 3339 section 5.1](https://www.rfc-editor.org/rfc/rfc3339#section-5.1).

For this exercise the caller has checked that both reports cover the complete month in UTC with matching boundary strings. The reader accepts UTC times ending in `Z`, with up to nine fractional digits. Appstle uses nine digits in the shared metadata of its revenue example.

## Who belongs in a recovery audience?

[Five equal payments, five different histories](audience.md) shows what to check before using a revenue report to select customers. Run the example locally or give the rows to your agent.

## Compare your handler

Send the reports in reverse order, then repeat the newer one. Where does your saved result first differ? For a [comparison of one Shopify handler](https://github.com/epistemedeus/shopify-revision-id-guard/blob/v1.0.2/README.md#compare-handlers), SameDayDesk charges 300 USD and returns a test you can rerun, with the first disagreement marked if one occurs.

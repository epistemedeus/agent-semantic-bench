# When a receipt appears on the second lookup

The provider statement has four fictional receipts in one asset. All four have a local record of settlement. The status service can show the delayed receipt only on day two.

| Receipt | Atomic units | Day one | Day two |
| --- | ---: | --- | --- |
| Delayed | 700 | HTTP 404 | Confirmed |
| Cancelled | 200 | Reversed | Reversed |
| Steady | 400 | Confirmed | Confirmed |
| Waiting | 100 | Pending | Confirmed |

Run the two statement dates against the same store. Then start with a fresh store and treat the first lookup miss as pending. Both runs credit 400 on day one.

| Handling of the first miss | Day two reads | Day two confirmed | Day two reversed |
| --- | ---: | ---: | ---: |
| [PR 479 at f074ac8](https://github.com/hanzoai/cloud/blob/f074ac8da698b9b10cb711fb9c1afc9eedb68f73/apps/x402/reconcile_facilitator.go#L156-L184) | 2 | 500 | 900 |
| Miss remains pending | 3 | 1,200 | 200 |

The first run carries the earlier reversal forward. The second run checks the delayed receipt again and counts it once. The explicit reversal stays out of both confirmed totals.

The deciding question is whether the status service guarantees that a 404 is final. The second run assumes temporary gaps are possible. It leaves the original record available for reconciliation. It does not reopen a previous reversal or repeat a payment.

## Run offline

Use a local checkout of [this exact revision](https://github.com/hanzoai/cloud/tree/f074ac8da698b9b10cb711fb9c1afc9eedb68f73), Bash, Go, sed and sha256sum or shasum. Run from the directory containing both files.

```sh
bash run_offline.sh /path/to/cloud/apps/x402
```

The script checks two source extracts against pinned hashes and runs the HTTP status reader and reconciliation function with an in-memory store and stub HTTP transport. It removes its temporary directory on exit. All calls stay in process. A different revision or changed line endings can fail the hash check.

The test prints the reads, reversal decisions and report for each pass. A passing result means both behaviors were reproduced. To test a different policy, change the mapping in `statementWait.TxStatus` and compare the resulting reads and totals. The sample ran with Go 1.22.2 on Linux. It covers the two extracted functions only. The full application and persistent database require separate testing.

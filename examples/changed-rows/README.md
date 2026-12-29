# Every record arrived. Which one is stale?

A warehouse sees **Ready** for lot 1. The production team sees **Hold**. Both screens have all 101 lots. What would you ask for before releasing it?

Try the cases below with a teammate. Let one person see the exported records and another see the source. Agree on the **one record** that would settle the question, then compare it across the two views.

Both examples use synthetic records and pinned open-source connectors. No store, factory, customer data or live service credentials are involved.

## A change between two pages

The [Tulip example for Fivetran](https://github.com/fivetran/community_connectors/blob/7a792faeccd094d41b5a542d8454c592c5e84861/tulip_interfaces/connector.py#L824-L922) reads a page of 100 lots, then requests higher sequence numbers. Consider these two histories.

| Time, UTC | A | B |
|---|---|---|
| Before noon | Page one includes lot 1 as Ready | Same |
| 12:00:00 | A worker changes lot 1 to Hold | No edit |
| 12:01:01 | Lot 101 changes to Done | Same |
| Second page | Returns lot 101 as Done | Same |
| Next sync | Reads edits strictly after 12:00:01 | Same |

In the replay, the pages, saved checkpoints and emitted records are identical in A and B. Even a retry leaves the same 101 IDs. **Read lot 1 again at the source.** That is the first observation that distinguishes the histories in this test.

**[Try it with four CSV files](warehouse/).** Keep the export fixed. Did the source change before the cutoff or one second after it? Compare one row in a spreadsheet or run the same test with LogiParity.

### Try the boundary

Change the gap between the two edits. The connector saves the largest update timestamp and subtracts 60 seconds for the next request. It uses a strict comparison. An edit exactly on the lower bound is out.

| Time between edits | Next upserts | Different lots after the retry |
|---|---:|---:|
| 59 seconds | 2 | 0 |
| 60 seconds | 1 | 1 |
| 61 seconds | 1 | 1 |
| 61 seconds, same source snapshot for both pages | 101 | 0 |
| 61 seconds, only 100 lots so both edits are behind the cursor | 100 | 0 |

**What to verify in an integration.** Does the second request see the newer edit while the earlier row keeps its original sequence? Inspect the second page's returned timestamp and the filters the source actually accepted. The [guide author](https://community.tulip.co/t/16483/3) says sequence numbers stay fixed on edits. The [API reference](https://support.tulip.co/apidocs/list-records-of-a-tulip-table) distinguishes strict and inclusive filters. We model a fresh view per request and also test a fixed snapshot. Actual filter support and cross-request visibility require confirmation in the relevant environment.

### Replay with Python 3.12

From this directory in a disposable checkout, use the GitHub CLI to obtain the exact upstream file. Inspect it before running. The script checks its SHA-256 and substitutes the clock, HTTP reads and SDK operations. The simulation uses the standard library.

```sh
set -eu
cd tulip
work=$(mktemp -d)
cp check.py expected.json "$work/"
cd "$work"
gh api -H 'Accept: application/vnd.github.raw+json' \
  'repos/Fivetran/community_connectors/contents/tulip_interfaces/connector.py?ref=7a792faeccd094d41b5a542d8454c592c5e84861' \
  > connector.py
python3.12 -I -S -B check.py connector.py > trials.json
python3.12 -I -S -B -c 'import json; assert json.load(open("trials.json")) == json.load(open("expected.json"))'
```

Read [the six trials](tulip/expected.json) or change the gap in [check.py](tulip/check.py). The gap is measured in source timestamps. A slow run by itself does not establish a missed edit.

## A cancellation absent from the search

A second team sees a subscription marked **Active** after a cancellation. Is the answer missing from the source search, or did an old answer overwrite a new one?

1. Match the store, full contract ID and order relationship. For a renewal, confirm the link to that specific order. With authorized access, compare a [direct contract read](https://shopify.dev/docs/api/admin-graphql/latest/queries/subscriptionContract) to the search result.
2. Check the exported file, then the committed records. A successful empty search, an interrupted download and a missing status have different remedies.
3. On conflict, read the same contract again. Never infer cancellation from absence. [Compare revision IDs for equality](https://shopify.dev/changelog/posts/shopify-ids-are-opaque-strings-and-will-no-longer-imply-order). In this example revision 7 follows 90.

Our fixture indexes the contract on November 5 and cancels it on November 15. Restarting from November 11 misses the cancellation again. A scheduled backfill covering November 5 emits it. In a separate control, a fresh job supplied with an old Active row advances its cursor and commits that row. The illustrative support check asks for current confirmation, records one correction, and leaves the other shop's contract alone.

[Shopify's explanation](https://community.shopify.dev/t/40200/4) concerns Admin API 2026-10. The [Estuary connector](https://github.com/estuary/connectors/issues/5955) pinned here targets 2026-01. The mismatch is a fixture input. The test measures what the connector and example consumer do with it.

### Replay with Python 3.14

Start from this example directory. Use an isolated Linux environment with Python 3.14, Git, GitHub CLI and uv. The checkout is larger than the Tulip case. Setup needs network access for the pinned repository and dependencies. The replay uses synthetic HTTP responses.

```sh
set -eu
example="$PWD/shopify"
work=$(mktemp -d)
gh repo clone estuary/connectors "$work/connectors" -- --filter=blob:none --no-checkout
cd "$work/connectors"
git checkout -q --detach 4c39b0864b3668e7fde62634833aa4ab25a8a43f
ulimit -v 2097152
test "$(git rev-parse HEAD 2>/dev/null)" = 4c39b0864b3668e7fde62634833aa4ab25a8a43f
test "$(git write-tree 2>/dev/null)" = f6783d564c694452085a9527442d4445d9e38149
git diff --quiet -- source-shopify-native estuary-cdk pyproject.toml uv.lock 2>/dev/null
export UV_CONCURRENT_BUILDS=1 UV_CONCURRENT_INSTALLS=1 RAYON_NUM_THREADS=1 UV_PYTHON_DOWNLOADS=never
uv run --frozen --no-dev --package source-shopify-native --python 3.14 python "$example"/replay.py > "$work/actual.json"
cmp "$work/actual.json" "$example"/evidence.json
```

See the [replay](shopify/replay.py) and [results](shopify/evidence.json). Compare `miss`, `too_recent`, `recovered` and `forced_late` under `capture`. The one-correction rule is in `illustration`. The saved source and destination in this comparison are fixtures, so findings are about the specified code paths only.

## Carry this into a handoff

Give the recipient a fictional row, the edit they expect to see, the window the reader requested and the value it actually committed. Ask which one they would trust and what evidence would change that decision. Keep the same case for the next version.

For help adapting a replay, [describe the discrepancy](mailto:contact@samedaydesk.com?subject=Changed%20row%20replay) with invented values. A before value, an expected value and the tool doing the import are enough to start.

# Did the pause ever reach the warehouse?

A customer pauses a subscription and later reactivates it. Four handlers finish at **active, revision 101**. Three miss the pause at one of two possible packing cutoffs.

Run [pause.mjs](pause.mjs) with Node.js 22 or later. One fictional contract, five deliveries, no dependencies. The table shows the status in the local copy. No orders are released.

```sh
node pause.mjs
```

```text
Decision                 Same rev?  Lost retry Arrival    Read
read unavailable         active     active     paused     active
retry succeeds           active     active     paused     paused
duplicate                active     active     paused     paused
late active message      active     paused     active     paused
new activation           active     active     active     active
```

**Put the packing cutoff after “retry succeeds”.** A handler that ignores an unchanged revision misses the pause. So does one that marked delivery P complete when a read failed. Now move the cutoff down to “late active message”. Taking the last payload reopens the order too early.

## What to compare

* **Delivery.** P arrives three times. A failed read leaves P unfinished. The next attempt saves the pause. The third copy has nothing left to do. For [classic webhooks](https://shopify.dev/docs/apps/build/webhooks/verify-deliveries#ignoring-duplicates), retries share an `X-Shopify-Webhook-Id`.
* **Revision.** [A pause or activation](https://shopify.dev/docs/apps/build/purchase-options/subscriptions/contracts#revision-id) keeps the same `revision_id`. Starting as early as [January 18, 2027](https://shopify.dev/changelog/posts/shopify-ids-are-opaque-strings-and-will-no-longer-imply-order), a newer revision can also have a lower ID. This example gives an old delivery A the higher number, 102.
* **State.** For each unfinished delivery, the Read column uses a scripted current snapshot. When A arrives the current contract is still paused. Only R, a fresh activation, should resume it.

Try your own decision in `play()`. Compare the state after each delivery and the two changes, P then R. Run `node pause.mjs --first-read-works`. Now Lost retry agrees with Read at every step. A test that always gets a response would miss that bug.

This is a sequential cache exercise. The first row keeps the old cached value during a failed read. Leave fulfillment on hold until you can confirm the current state. In an app, acknowledge delivery after durable intake, then track completion separately so unfinished work can retry.

**One trap in local testing.** In [two fresh local-storefront v0.5.0 shops](https://github.com/0xtlt/local-storefront/issues/385), a pause changed the revision from 1 to 2. The equality shortcut passed there. The unchanged-ID case above follows Shopify’s documented behavior.

For a code review, [Shopify Revision ID Guard](https://github.com/marketplace/actions/shopify-revision-id-guard) locates numeric order comparisons. Use the replay to check what the handler actually saves.

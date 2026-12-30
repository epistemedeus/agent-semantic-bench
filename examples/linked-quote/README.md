# Reopen the same checkout. Which price survived?

A buyer sees **$470 accepted** for ten units of safety gloves. Reopening the same Checkout can return **$480** in this [in-memory gateway](https://github.com/swapnull-in/ucp-supplier-gateway/tree/05b2d7fe882269067122da9d8f626b2f11cbdece). The difference comes from which resource took the buyer's proposal.

The clearest case starts with an accepted $475 quote. Here is the `both-accepted` run from [the six recorded cases](evidence.json). A and B are different quote IDs. Amounts in the file are USD cents.

| Operation | Quote | Adjustment | Total |
| --- | --- | ---: | ---: |
| Create Cart, then create Checkout from it | A accepted | -$5 | $475 |
| Propose $470 on the linked Cart | B accepted | -$10 | $470 |
| Read Cart | B accepted | -$10 | $470 |
| Create Checkout again with only `cart_id` | A accepted | -$5 | $475 |
| Read Cart again | A accepted | -$5 | $475 |

The two Creates used distinct operation keys. The second returned HTTP 200, the same Checkout ID and no warning. Checking the Checkout ID and the status `accepted` alone misses the change.

## Controls

* With an initial $480 quotation, sending the $470 proposal to **Checkout** left both resources at $470. Sending it to **Cart** gave an accepted $470 response, then $480 on both after reopening.
* In a fresh run, just reading Checkout after the Cart proposal was enough for the next Cart read to show $480. The order of observations matters.
* Two attempts to accept an old ID returned `quote_changed` and left the newer accepted or pending state in place. Neither attempt is needed for the first example.

[Cart Update](https://github.com/swapnull-in/ucp-supplier-gateway/blob/05b2d7fe882269067122da9d8f626b2f11cbdece/src/ucp/cart-routes.ts#L86-L108) saves the Cart. [Repeat conversion](https://github.com/swapnull-in/ucp-supplier-gateway/blob/05b2d7fe882269067122da9d8f626b2f11cbdece/src/ucp/checkout-routes.ts#L100-L118) renders the existing Checkout. [Rendering](https://github.com/swapnull-in/ucp-supplier-gateway/blob/05b2d7fe882269067122da9d8f626b2f11cbdece/src/ucp/checkout-routes.ts#L57-L85) writes its lines and quote back to the Cart.

This is a local mock using UCP 2026-08-25 and a vendor extension. The [current discussion](https://github.com/Universal-Commerce-Protocol/ucp/discussions/1324#discussioncomment-20911036) considers a newer rule. A useful test for that proposal is to check the quote ID, subtotal, adjustment and total after reopening. If the update was forwarded, both resources should keep B. If the business refused it, the buyer should see the refusal at update and A should remain on both.

## Replay the observations

Place [replay.mts](replay.mts) and [evidence.json](evidence.json) in an empty directory. We used Node 22.24.0, pnpm 12.16.1 and GitHub CLI.

```sh
set -eu
mkdir gateway
gh api repos/swapnull-in/ucp-supplier-gateway/tarball/05b2d7fe882269067122da9d8f626b2f11cbdece > gateway.tgz
tar -xzf gateway.tgz --strip-components=1 -C gateway
cp replay.mts gateway/
cd gateway
pnpm install --frozen-lockfile --ignore-scripts
node --import tsx replay.mts > ../observed.json
cmp ../observed.json ../evidence.json
```

The test uses the project's simulated Acme account, SG-220 fixture, a fixed clock and Fastify injection. It opens a new instance per run. Its assertions capture that revision's behavior, including the reversal. The 58 responses use aliases for generated IDs within each run. It never completes an order or takes payment.

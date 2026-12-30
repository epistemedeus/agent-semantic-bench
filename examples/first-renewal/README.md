# One order, one renewal due. Did it renew?

Lee expected a refill. A gift box was the only order on Lee's email that day. A count by email pairs the gift with the missing refill. The counts balance, but nobody has matched a renewal to subscription S-41.

[Download the editable example](./First-renewal-check.xlsx?raw=true) and start with Lee in row 9. The six orders and five subscriptions are fictional. Yellow cells are inputs.

| Try these changes in row 18 | Email gap | Result in H9 |
| --- | ---: | --- |
| Start with the one-time gift | 0 | No linked renewal |
| Change D18 to `Renewal`, leave the link empty | 0 | Check evidence |
| Enter `S-41` in E18 | 0 | Renewal found |
| Substitute a different subscription ID | 0 | No linked renewal |

**For the person checking the cutover.** Use one row per distinct Shopify order. The [CSV export](https://help.shopify.com/en/manual/fulfillment/managing-orders/exporting-orders) can spread several items from one order over several rows. Confirm order type and subscription identity in the subscription system. In Loop, [tags](https://help.loopwork.co/en/articles/12732642-subscription-tags) can help if configured. With authorized read access, [look up an order by Shopify ID](https://developer.loopwork.co/reference/read-subscription-by-order-shopify-id-1) when the link is missing. A missing link is a reason to investigate before retrying a charge.

**For the person evaluating an agent.** Ask it to identify which expected renewal has a matching order, which needs evidence, and which might have two orders. In the starting file, Mei has one match, Eli needs the order type checked, Jo has a different subscription, and Tia has two distinct matches. A match establishes an order link. Check payment status separately.

The exercise covers one store, one day and one due subscription per email. It extends [The Night Marketer's migration checklist](https://thenightmarketer.com/blog/shopify-subscription-migration-the-complete-guide-to-moving-from-recharge-or-skio-to-loop) with a case that survives order deduplication and can escape a spot check.

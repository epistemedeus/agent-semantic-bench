# Which invoice changed?

A supplier delivers ten units at $50 each. The buyer accepts six on receipt R1 and four on R2. Invoice A covers R1 and has been paid $300. Invoice B covers R2 for $200 and is awaiting review.

The buyer then corrects one receipt down by one unit. In either case the buyer now has nine accepted units worth $450 and has already paid $300. **Can you tell how much of B the receipts support?**

[Try the inputs](order.json) · [Open the results in a spreadsheet](findings.csv) · [Read the calculation](compare.mjs)

## When each invoice names the receipt it bills

| Buyer correction | Support for A | Paid above support on A | Support for B | Unsupported on B |
|---|---:|---:|---:|---:|
| Original receipts | $300 | $0 | $200 | $0 |
| R1 falls from six to five | $250 | $50 | $200 | $0 |
| R2 falls from four to three | $300 | $0 | $150 | $50 |

Deducting the $300 already paid from $450 gives $150 both times. With R1 corrected, that shortcut moves A's $50 discrepancy onto B. The next useful question is **which receipt line was corrected?** If the reference is missing, keep the two possibilities together. Do not add the alternatives in the spreadsheet.

## When the agreement pools receipts

Suppose all units on the order line are interchangeable and prior paid quantities consume the pool first. Then either correction leaves three units of support for B, worth $150. The same records answer different questions under the two agreements. Record the matching basis along with the result.

**A check against guessing.** Try accepting five units on each receipt and billing five on each invoice. Correct R1 down to four. Point A at R1, then at R2, with B taking the other receipt. The discrepancy follows the link even though every original quantity is five. The test file runs this pair. If the invoice link is missing, receipt matching needs that reference. A rule that explicitly pools the units can still run.

This example holds the price, unit and currency fixed. Each case starts with the original receipts and one buyer correction. Amounts measure support from the selected receipts. Any payment, credit or recovery calls for a separate decision.

## Replay locally

Save order.json, findings.csv and both .mjs files together. With Node.js 22 or later, run

```sh
node compare.mjs
node --test compare.test.mjs
```

The first command prints the comparison in cents. The second checks both allocation rules, missing references, row order and the saved table. To inspect another quantity, change the decrease in a copy of [order.json](order.json) and run the first command. Try five units. Only the six-unit receipt could absorb that correction.

## Basis of the example

This is an independent fictional extension of [the six-plus-four example](https://github.com/Universal-Commerce-Protocol/ucp/issues/1153#issuecomment-8265008633) in the Universal Commerce Protocol discussion. [The payment follow-up](https://github.com/Universal-Commerce-Protocol/ucp/issues/1153#issuecomment-8265258888) raises the effect of a later correction. [Microsoft's description of three-way matching](https://learn.microsoft.com/en-us/dynamics365/finance/accounts-payable/accounts-payable-invoice-matching) explains the role of the receipts selected for an invoice. [A separate price example](https://gist.github.com/epistemedeus/22557144ff63d9ee5f27b59b7c1404c8/049b74e70c92df179421b6387f16cddecc4cd408#file-readme-md) changes the rate on an early delivery while keeping the line total fixed. The [December 15 draft](https://github.com/Universal-Commerce-Protocol/ucp/blob/db5244801ecee17e4c80a72637a1c27dd000b7d2/docs/specification/shopping/extensions/b2b-reconciliation.md#L153-L178) checks cumulative billed quantities. The example adds an optional way to locate a variance. It uses illustrative fields and assumes both invoices are for goods at the approved price with zero tolerance.

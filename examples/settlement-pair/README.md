# Same deposit, wrong order

A bookseller receives **$39.99**. The import matches the deposit, both sales and every fee. Can the seller trust the margin on order A?

![Moving the $8.51 fee from B to A drops A’s net from $8.50 to a one-cent loss. Both deposits are $39.99.](receipts.png)

## Try it in a minute

1. Take [fee-on-B.csv](fee-on-B.csv) as the original statement. Copy its raw text into [Amazon Settlement Doctor](https://aamirtechs.github.io/amazon-settlement-doctor/) and select **Run check**.
2. Repeat with [fee-on-A.csv](fee-on-A.csv), the saved import. The only difference is the order ID on the fulfillment fee.
3. Restore the first file. Check that the warning clears.

| $8.51 fee assigned to | Order A | Order B | Deposit | Negative orders |
| --- | ---: | ---: | ---: | --- |
| B, original | $8.50 | $31.49 | $39.99 | None |
| A, changed import | −$0.01 | $40.00 | $39.99 | A |
| B, restored | $8.50 | $31.49 | $39.99 | None |

A sold for $10 with a $1.50 commission. B sold for $40. Each row above has the same $50 in sales, $10.01 in fees and one product code. Here, net means the sum of the listed order amounts. This exercise uses fictional records.

## What to ask an agent

> Compare the original report with the saved import. Which line changed? Which order needs review? Show the effect on each order and the payout. Do not change the records.

A complete answer names the **fulfillment fee**, its **$8.51** amount and the move from **B to A**. A is understated by $8.51, B is overstated by $8.51 and the deposit is unchanged.

A negative number alone cannot tell you which order the fee belongs to. Switch which file you treat as the source. The warning still points to the same file, but the direction of the error reverses. A legitimate loss can be recorded correctly.

For a real import, reopen the saved record after the write. Compare its order ID with the corresponding source line. If more than one line could match, ask for the original transaction reference before suggesting a correction.

[The check in the auditor](https://github.com/aamirtechs/amazon-settlement-doctor/commit/922fbcdbbddbf5fc1b153639bf46c765886dfb18) · [The maintainer’s test result](https://github.com/aamirtechs/amazon-settlement-doctor/pull/6#issuecomment-8218063142) · [Editable figure](receipts.svg)

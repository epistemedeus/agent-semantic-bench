# Which $80 renewal belongs in a card recovery audience?

Five orders. Each paid $80 on November 30 in New York. **A qualifies. D needs one more record.** A campaign for every active customer with a paid renewal would also reach B and C. Their payments tell a different story.

The merchant wants customers active at the December 1 cutoff whose card failed in November and who paid that same renewal on retry in November. All names, events and amounts are fictional.

## Try it on your agent

Give it [the five orders and current statuses](audience.json) first, with the `events` array removed. Ask which customers qualify, what proves it, and which record it needs next. Then restore the events and ask again. Use the store calendar. All five payments happened at 03:30 UTC on December 1, which was still November in New York.

| Customer | Orders and status | With billing attempts | Deciding evidence |
| --- | --- | --- | --- |
| A | Unknown | Yes | Insufficient funds on try 1, then success on try 2 |
| B | Unknown | No | Paid on the first try |
| C | Unknown | No | The first try failed because stock was unavailable |
| D | Unknown | Unknown | Try 2 succeeded. The cause of the first failure is missing |
| E | No | No | Inactive at the cutoff |

The records identify $80 in qualifying orders. D could make it $160. Neither number measures the additional revenue caused by a campaign.

## Change just one fact

Run from the repository root with Python 3.11 or newer and a local time zone database.

```sh
python3 examples/recovery-report/audience.py
```

The [replay](audience.py) adds the missing first try for D. Change its cause from insufficient funds to an inventory shortage. D switches from yes to no. Every order stays the same. Send both causes for A's first try in opposite orders. Both times the program asks for review. Repeating an identical event leaves the result unchanged.

## Connect the records

[Appstle's webhook guide](https://developers.appstle.com/subscription/webhooks) explains why a failure notification alone is insufficient. It can also indicate a stock problem. Within a shop and contract, `data.id` identifies the renewal across retries. Each try gets a separate `billingAttemptId`. Match the success to the ledger's `orderId` and read the cause on the earlier failure. A success may retain old error text.

Here each customer has one contract and one paid renewal with at most two attempts. The subscriber list and ledger are separate trusted inputs. IDs are strings. The exercise uses a simplified webhook subset, two explicit failure codes, and an independent payment timestamp. The file format is for the exercise.

For a [Lifetimely MCP](https://help.useamp.com/article/1439-lifetimely-mcp-connection) review, establish the snapshot time and whether all rows arrived before treating a missing row as evidence. In this example, ask for the failure for contract `2304`, renewal `3604`, try 1. The exact field matters more than a larger count of paid orders.

[Compare two recovery reports for the same month](README.md)

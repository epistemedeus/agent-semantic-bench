# Two EWS exports, 21 calls each. Who needs a follow-up?

**Team exercise for Exchange Online.** Both reports have two apps and the same calls by SOAP action. Can you find the owner who needs a question even though their app is missing from both?

This fictional case takes two minutes on paper. For a browser replay, save [the earlier export](earlier.csv) and [the later export](later.csv) and open them one at a time in the [free EWS brief](https://tradeoff.epistemedeus.workers.dev/ews?src=github). You can also use the SQL below.

## First pass for the analyst

1. Open `earlier.csv` and `later.csv` separately. Group by AppID and SOAP action in each. Each file has 12 FindItem, 6 GetItem and 3 GetFolder calls. Match full IDs within one tenant. Only the last digit is shown here.
2. Compare the two sets of IDs. The earlier set is 1 and 2. The later set is 1 and 4. Before reading the next step, list the people you would ask.
3. Open [the expected jobs](expected.csv), a worksheet of expected jobs from a fictional runbook. It assigns one accountable role per AppID. Start with all three rows, then add observed IDs without a match. Keep each report in its own column.

| ID ends in | Earlier calls | Later calls | Route to | What to ask |
| --- | ---: | ---: | --- | --- |
| 1 | 18 | 18 | Workplace | Which build passed a room rescheduling test? A read does not establish a successful change. |
| 2 | 3 | Absent | Records | Did the archive index move, stop or miss a scheduled run? Check the change record. |
| 3 | Absent | Absent | Recovery | Where is the last quarterly restore result? |
| 4 | Absent | 3 | Service desk | Identify the app and assign an owner. Did it replace 2? Equal counts cannot establish that. |

## Handoff for the coordinator

> Recovery team, please check the last quarterly restore drill. Record its UTC date, build, API used, outcome, internal run reference and next due date in the client ticket. If there is no record, who will schedule a test and by when? Please keep logs and mailbox details with the client.

Keep the question open until the owner verifies the workflow. If the restore instead shares ID 1 with another job, even two sightings of 1 cannot tell you whether the restore ran. Keep one accountable owner and track each job under that owner.

**What did the totals miss?** Comparing the reports alone surfaces 2 and 4. Subtracting both observed sets from the expected set also surfaces 3. Remove 3 from the worksheet and that question vanishes while all reported counts stay unchanged. Build the worksheet from the runbook and service owners before reviewing totals.

[Microsoft's report guide](https://learn.microsoft.com/en-us/microsoft-365/admin/activity-reports/ews-usage?view=o365-worldwide) describes weekly aggregation of successful calls and a possible 10-day delay. Absence means there is no matching row in that export. It cannot establish retirement, failure or a safe configuration change.

## Reuse with a client

Put the next check on the service ticket. Record the last verified run, the person who owns the next decision, and the evidence that would close it. Keep the exports with the client.

For a team using the [EWS Client Pack](https://tradeoff.epistemedeus.workers.dev/order/ews?src=github), [register.csv](register.csv) expresses the same three jobs in the register format. Use the later file as the primary export. Look for one ID in both reports, one in each alone, and one present only in the register. The free worksheet and SQL produce the same four decisions.

## Optional local replay

With the three sample files together, start `sqlite3 :memory:` in their folder and paste the block below. It uses only these clean fixtures. Blank counts represent absent rows. The worksheet is independent of any product import format.

```sql
.mode csv
.import earlier.csv a
.import later.csv b
.import expected.csv jobs
.mode column
WITH
  first_report AS (
    SELECT TenantID, AppID, sum(CallVolume) AS earlier
    FROM a GROUP BY TenantID, AppID
  ),
  second_report AS (
    SELECT TenantID, AppID, sum(CallVolume) AS later
    FROM b GROUP BY TenantID, AppID
  ),
  all_ids AS (
    SELECT TenantID, AppID FROM jobs
    UNION SELECT TenantID, AppID FROM a
    UNION SELECT TenantID, AppID FROM b
  )
SELECT substr(AppID,-1) AS ending, earlier, later,
       coalesce(OwnerRole,'Service desk') AS route
FROM all_ids
LEFT JOIN jobs USING (TenantID, AppID)
LEFT JOIN first_report USING (TenantID, AppID)
LEFT JOIN second_report USING (TenantID, AppID)
ORDER BY TenantID, AppID;
```

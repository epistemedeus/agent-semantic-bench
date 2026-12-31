# Two worklogs, one hour, wrong client

A consultant worked 30 minutes for each of two clients in September. A colleague logs one minute **in October**. Can your September report still bill each client for 30 minutes?

Run this [fictional two-client case](report.sql) with SQLite 3.25 or later. It runs in memory without Jira access.

```sh
sqlite3 -bail -header -column ':memory:' < report.sql
```

| How the report finds work items | Rows | Minutes | Client A | Client B |
| --- | ---: | ---: | ---: | ---: |
| Search only | 1 | 30 | 0 | 30 |
| Append the cached list of busy items | 2 | 60 | 0 | 60 |
| Deduplicate the combined list | 1 | 30 | 0 | 30 |
| Refresh the busy items and take the union | 2 | 60 | 30 | 30 |
| Read both items independently | 2 | 60 | 30 | 30 |

**The second and last reports agree on the row count and the hours.** The second includes B’s September entry twice. A’s entry never reaches the report.

## How the minute changes September

[Atlassian announced a rollout beginning January 11, 2027](https://developer.atlassian.com/changelog/#CHANGE-3657). Jira Cloud searches will see the latest 1,000 worklogs on each item. A [developer discussion](https://community.developer.atlassian.com/t/105095) proposed supplementing date search with the keys of items above that limit. Here is a regression case for the moment a key crosses the line.

* At the previous count, A has one September record followed by 999 October records. B has 1,000 August records followed by one in September. Only B is on the saved list.
* One more October entry brings A to 1,001. Its September record moves just outside the search window. B still comes back from the September search and is also on the saved list.
* Assume every requested [worklog page](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-worklogs/) arrives. A perfect read of B still cannot retrieve A.

## Try this in a release check

1. Pin the same project scope, reporting interval, time zone and viewer. Use an independent list of the two work items for the reference run. Read their visible worklogs to the last page. Compare September before and after the October addition.
2. For the optimized run, refresh changed work items before trusting the list of large items. Combine candidate keys by set union before fetching their rows. If you cannot establish coverage, flag the affected report for reconciliation.
3. Compare each worklog ID, its client and seconds, including how many times it occurs. In the example, the last two queries identify the duplicate `B/1001` and the missing `A/1`. Use Jira worklog IDs in a real comparison.
4. Remove the last October record with `DELETE FROM logs WHERE item='A' AND seq=1001;` just before the first view and run it again. The search-only result should recover to 30/30. Appending B still double-counts it.

This is a model of candidate selection with synthetic data. Creation, update and start order agree within each item. All entries are visible to one viewer. The refreshed list uses full counts as a reference, with no assumed production cost or consistency guarantee. No vendor deployment was tested.

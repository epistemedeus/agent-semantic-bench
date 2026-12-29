# Was lot 1 already on hold?

At 12:02 UTC the warehouse export says **Ready**. The production system now says **Hold**. Did the export miss an edit, or did the edit arrive later?

Open the [warehouse export](warehouse.csv) and find ID 1. It's the last row. Compare it with the first row in [the later read](later.csv). Check the timestamps before blaming the sync.

| Source for the comparison | Stage for lot 1 | Updated at, UTC | What you can conclude |
| --- | --- | --- | --- |
| [Later read](later.csv) | Hold | 12:02:01 | The change you can see happened one second after export. That read alone cannot settle what was true at 12:02. |
| [Saved source at 12:02](at_cutoff.csv) | Ready | 11:59:50 | In this history the warehouse got the right value. |
| [Alternative source at 12:02](production.csv) | Hold | 12:00:00 | In this history the export missed an earlier edit. |

**All three comparisons have 101 matching IDs and one Done lot.** The warehouse file is identical. The first and third comparisons flag the same two fields on the same lot. Only one establishes a missed update. Compare versions for the same moment to assess the export. Check current status separately before acting.

## Try the same decision on your team

Give one person the warehouse file and the later read. Ask them to name the single row and time they would need to resolve the difference. Then give them one of the two saved sources. Change the edit time and try it again. If no historical version exists, leave the historical question open.

## Replay with LogiParity

The CSVs use two column layouts. The [mapping](lots.yaml) joins by ID and compares stage and update time. In a fresh directory with the four CSVs and the YAML, use Node 22 and the released [LogiParity](https://github.com/Nutts5796/logiparity) package.

```sh
printf '%s\n' '{"private":true,"dependencies":{"logiparity":"1.2.1"}}' > package.json
npm install --ignore-scripts --no-audit --no-fund --registry=https://registry.npmjs.org
for file in later at_cutoff production
do
  sed -e "s|./production.csv|./$file.csv|" -e "s|dir: ./report|dir: ./report_$file|" lots.yaml > "$file.yaml"
  echo "Reference $file.csv"
  code=0
  node_modules/.bin/logiparity check --config "$file.yaml" || code=$?
  echo "Exit $code"
  case "$code" in 0|1) ;; *) exit "$code" ;; esac
done
```

Expected exits are **1, 0, 1**. In each flagged run, check the JSON report for the exact times on lot 1. Both the stage and the timestamp differ. Both aggregates agree. The comparison tells you what changed. It cannot tell you why the systems diverged.

The records are fictional, dated January 1, 2026. The two saved sources and the common warehouse export come from the [two-page simulation](../#a-change-between-two-pages), after a retry with a 61-second gap, with and without the edit at noon. We chose 12:02 for this exercise and added the later edit to the matching history. No production records are involved.

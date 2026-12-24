"""Build the alternate corpus from a fresh copy of app/."""
import json
from pathlib import Path

path = Path("enterprise_data/data/subjects_enrollment.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
for row in rows:
    if row["subject_id"] == "SUBJ-0206":
        row["prior_washout_days"] = 6
path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

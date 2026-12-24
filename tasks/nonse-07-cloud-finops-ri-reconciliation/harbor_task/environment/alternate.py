"""Build the alternate corpus from a fresh copy of app/."""
import json
from pathlib import Path

path = Path("enterprise_data/data/finops_emails.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
for row in rows:
    if row["thread_id"] == "THR-RI-EXCHANGE":
        row["body"] = (row["body"].replace("2026-11-16T", "2026-11-18T")
                       .replace("recurring 41 cents", "recurring 43 cents"))
    if row["thread_id"] == "THR-GCP-SLA":
        row["body"] = row["body"].replace("19,725", "16,325").replace("197.25", "163.25")
path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

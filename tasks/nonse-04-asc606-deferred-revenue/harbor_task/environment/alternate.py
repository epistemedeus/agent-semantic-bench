"""Build the alternate corpus from a fresh copy of app/."""
import json
from pathlib import Path

path = Path("enterprise_data/data/amendments_emails.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
for row in rows:
    if row["email_id"] == "EML-5005":
        row["added_services"][1]["service_start"] = "2027-01-01"
        row["body"] = row["body"].replace("2026-12-01", "2027-01-01")
path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

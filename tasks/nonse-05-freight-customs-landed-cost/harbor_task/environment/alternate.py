"""Build the alternate corpus from a fresh copy of app/."""
import json
from pathlib import Path

path = Path("enterprise_data/data/customs_rulings_emails.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
for row in rows:
    if row["email_id"] == "EML-0041":
        row["subject"] = "CBP exam completed for SHP-2026-007"
        row["body"] = "CBP intensive exam completed for SHP-2026-007. Exam fee applies."
path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

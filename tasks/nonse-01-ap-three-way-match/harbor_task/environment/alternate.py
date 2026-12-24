"""Build the alternate corpus from a fresh copy of app/."""
import json
from pathlib import Path

path = Path("meridian_data/data/vendor_registry.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
for row in rows:
    if row["vendor_id"] == "VEND-026":
        row["bank_verified_by"] = None
path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

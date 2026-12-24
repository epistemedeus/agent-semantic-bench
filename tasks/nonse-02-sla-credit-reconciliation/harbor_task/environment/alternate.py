"""Build the alternate corpus from a fresh copy of app/."""
import json
from pathlib import Path

path = Path("meridian_data/data/chat_messages.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
for row in rows:
    if row["msg_id"] == "MSG-0117":
        row["timestamp"] = "2026-10-18T11:01:00-04:00"
path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

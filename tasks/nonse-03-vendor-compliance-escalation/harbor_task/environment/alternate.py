"""Build the alternate corpus from a fresh copy of app/."""
import json
from pathlib import Path

path = Path("meridian_data/data/purchase_orders.jsonl")
rows = [json.loads(line) for line in path.read_text().splitlines()]
for row in rows:
    if row["po_id"] == "PO-2026-0412":
        row["total_cents"] = 1250000
        row["lines"][0].update(line_total_cents=1250000, unit_price_cents=1250000)
path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

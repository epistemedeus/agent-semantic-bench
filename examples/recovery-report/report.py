"""Synthetic get_analytics_payments extracts for one closed UTC month."""
import re
from datetime import datetime


def instant(value):
    pattern = r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?Z"
    match = re.fullmatch(pattern, value, re.ASCII) if isinstance(value, str) else None
    if not match:
        raise ValueError("unsupported dataAsOf")
    seconds, fraction = match.groups("")
    return datetime.fromisoformat(seconds), fraction.ljust(9, "0")


def keep(months, report):
    meta, data = report["meta"], report["data"]
    key = (meta["shop"], meta["from"], meta["to"], meta["currency"])
    counts = tuple(data[f] for f in ("recoveredCount", "underRecoveryCount", "lostCount"))
    if not all(key) or any(type(n) is not int or n < 0 for n in counts):
        raise ValueError("incomplete key or counts")
    as_of = instant(meta["dataAsOf"])
    if key not in months or as_of > months[key][0]:
        months[key] = (as_of, counts)
    elif as_of == months[key][0] and counts != months[key][1]:
        raise ValueError("conflicting counts at the same instant")


def december(fraction, recovered, lost):
    return {
        "meta": {"shop": "demo.invalid", "currency": "USD", "timeZone": "UTC",
                 "from": "2025-12-01T00:00:00Z", "to": "2026-01-01T00:00:00Z",
                 "dataAsOf": f"2026-01-03T09:00:00.{fraction}Z"},
        "data": {"recoveredCount": recovered, "underRecoveryCount": 0, "lostCount": lost},
    }


early = december("120", 2, 3)
late = december("120000001", 3, 2)

if __name__ == "__main__":
    assert instant(early["meta"]["dataAsOf"]) == instant("2026-01-03T09:00:00.120000000Z")
    for deliveries in ((early, late, late), (late, late, early)):
        months = {}
        for report in deliveries:
            keep(months, report)
        ((stamp, counts),) = months.values()
        assert counts == (3, 0, 2) and stamp == instant(late["meta"]["dataAsOf"])
    print("December 2025 in either order: 3 recovered, 0 under recovery, 2 lost")

"""Replay the fictional November 2026 review in audience.json with Python 3.11+."""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo


def instant(raw):
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        raise ValueError("Need an offset")
    return value


def decide(order, events, scope):
    """One trusted order row per customer and contract. At most two tries."""
    month, zone = scope["month"], ZoneInfo(scope["timeZone"])
    cutoff, paid = instant(scope["cutoff"]), instant(order["paidAt"])
    if (order["activeAtCutoff"] is False
            or paid.astimezone(zone).strftime("%Y-%m") != month):
        return "no"
    if order["activeAtCutoff"] is not True or paid >= cutoff:
        return "unknown"

    # Within this fixture there is one renewal per contract. Require a unique
    # success and any failure to bind to that renewal, regardless of delivery order.
    rows = {json.dumps(ev, sort_keys=True) for ev in events
            if ev["data"]["shop"] == order["shop"]
            and ev["data"]["contractId"] == order["contractId"]}
    pairs = [(ev["type"], ev["data"]) for ev in map(json.loads, rows)]
    wins = [d for kind, d in pairs if kind == "subscription.billing-success"]
    fails = [d for kind, d in pairs if kind == "subscription.billing-failure"]
    if len(wins) != 1 or len(wins) + len(fails) != len(pairs):
        return "unknown"
    win = wins[0]
    if (win["status"] != "SUCCESS" or win.get("orderId") != order["orderId"]
            or not win.get("id") or not win.get("billingAttemptId")
            or not win.get("attemptTime") or type(win.get("attemptCount")) is not int):
        return "unknown"
    success = instant(win["attemptTime"])
    if success >= cutoff:
        return "unknown"
    if win["attemptCount"] == 1 and not fails:
        return "no"
    if win["attemptCount"] != 2 or len(fails) != 1:
        return "unknown"
    fail = fails[0]
    if (fail.get("id") != win["id"] or fail.get("status") != "FAILURE"
            or not fail.get("billingAttemptId") or fail["billingAttemptId"] == win["billingAttemptId"]
            or type(fail.get("attemptCount")) is not int or fail["attemptCount"] != 1
            or not fail.get("attemptTime")):
        return "unknown"
    failed = instant(fail["attemptTime"])
    if failed >= min(success, paid):
        return "unknown"
    if failed.astimezone(zone).strftime("%Y-%m") != month:
        return "no"
    try:
        detail = json.loads(fail["billingAttemptResponseMessage"])
    except (ValueError, TypeError, KeyError):
        return "unknown"
    if not isinstance(detail, dict):
        return "unknown"
    return {"INSUFFICIENT_FUNDS": "yes", "INSUFFICIENT_INVENTORY": "no"}.get(
        detail.get("error_code"), "unknown")


def preview(case):
    # Check the order against an independent current subscriber list.
    subs, orders = case["subscribers"], case["orders"]
    answer = {}
    for sub in subs:
        customer = sub["customer"]
        answer[customer] = "unknown"
        def unique(key, source, row):
            return row.get(key) and sum(o.get(key) == row[key] and o.get("shop") == row["shop"]
                                        for o in source) == 1
        if not all(unique(k, subs, sub) for k in ("customer", "contractId")):
            continue
        same = [o for o in orders if all(o.get(k) == sub[k] for k in ("shop", "customer", "contractId"))]
        if len(same) != 1 or not all(unique(k, orders, same[0]) for k in ("customer", "contractId", "orderId")):
            continue
        try:
            answer[customer] = decide({**same[0], **sub}, case["events"], case)
        except (KeyError, TypeError, ValueError):
            pass
    return answer


def main():
    data = json.loads(Path(__file__).with_name("audience.json").read_text())
    expected = dict(A="yes", B="no", C="no", D="unknown", E="no")
    first = preview(dict(data, events=[]))
    assert first == dict(A="unknown", B="unknown", C="unknown", D="unknown", E="no")
    print("Orders and current status", first)
    for events in (data["events"], data["events"][::-1], data["events"] * 2):
        assert preview(dict(data, events=events)) == expected
    print("With recorded attempts", preview(data))

    # Keep the same orders. Supply D's missing first try, then change only its cause.
    missing = deepcopy(data["events"][0])
    row = missing["data"]
    row.update(id="3604", contractId="2304",
               billingAttemptId="gid://shopify/SubscriptionBillingAttempt/36041")
    for code, result in [("INSUFFICIENT_FUNDS", "yes"), ("INSUFFICIENT_INVENTORY", "no")]:
        row["billingAttemptResponseMessage"] = json.dumps({"error_code": code}, separators=(",", ":"))
        assert preview(dict(data, events=data["events"] + [missing])) == dict(expected, D=result)
        print("D with", code, result)

    conflict = deepcopy(data["events"][0])
    conflict["data"]["billingAttemptResponseMessage"] = row["billingAttemptResponseMessage"]
    for events in (data["events"] + [conflict], [conflict] + data["events"]):
        assert preview(dict(data, events=events)) == dict(expected, A="unknown")
    print("A with conflicting causes, in either delivery order", "unknown")


if __name__ == "__main__":
    main()

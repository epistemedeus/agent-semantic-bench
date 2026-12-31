"""Join a saved ScriptTag audit to app-specific receipts and a placement sample.

No network, store operations or file writes. Output is a redacted CSV sidecar.
"""
import argparse
import csv
import datetime
import json
import re
import sys
from urllib.parse import urlsplit

COLUMNS = ("source_row", "owner_row", "registration", "published_embed", "sample", "next_owner", "next_check")
BINDING = ("tagId", "extension", "embed", "feature", "template", "mountId")
SNAPSHOT = ("targetDomain", "scannedAt", "themeId")


def require(ok):
    if not ok:
        raise ValueError("invalid evidence")


def distinct(items):
    out = {}
    for key, value in items:
        require(key not in out)
        out[key] = value
    return out


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f, object_pairs_hook=distinct, parse_constant=lambda _: require(False))


def records(rows):
    require(isinstance(rows, list) and all(isinstance(r, dict) for r in rows))
    return rows


def filled(obj, *fields):
    return all(isinstance(obj.get(k), str) and obj[k].strip() for k in fields)


def numeric_id(v):
    return type(v) in (str, int) and re.fullmatch(r"[1-9][0-9]*", str(v))


def source_rows(report):
    require(report["schemaVersion"] == "1.0.0")
    require(filled(report, "targetDomain", "scannedAt", "finalUrl"))
    require(datetime.datetime.fromisoformat(report["scannedAt"]).utcoffset() is not None)
    final = urlsplit(report["finalUrl"])
    require(final.scheme == "https" and final.hostname == report["targetDomain"])
    require(report["fetch"]["statusCode"] == 200 and report["fetch"]["blockedReason"] is None)
    require(report["shopify"]["isShopify"] is True)
    rows = records(report["thirdPartyScripts"])
    require(type(report["summary"]["thirdPartyAtRiskCount"]) is int)
    require(len(rows) == report["summary"]["thirdPartyAtRiskCount"])
    if rows:
        require(report["asyncLoadDetected"] is True)
    unique = set()
    for r in rows:
        require(filled(r, "normalizedUrl", "host"))
        require(r["normalizedUrl"] not in unique)
        unique.add(r["normalizedUrl"])
        u = urlsplit(r["normalizedUrl"])
        require(u.scheme in ("http", "https") and u.hostname == r["host"])
    return rows


def tags(pages):
    """Require all pages for the supplied app query, including exact-src queries."""
    require(records(pages))
    after = None
    seen, by_id = set(), {}
    for n, page in enumerate(pages):
        require(page["after"] == after and page.get("errors", []) == [])
        conn = page["data"]["scriptTags"]
        for edge in records(conn["edges"]):
            tag = edge["node"]
            require(filled(tag, "id", "src", "displayScope"))
            require(re.fullmatch(r"gid://shopify/ScriptTag/[1-9][0-9]*", tag["id"]))
            source = urlsplit(tag["src"])
            require(source.scheme in ("http", "https") and source.hostname)
            require(tag["id"] not in by_id)
            by_id[tag["id"]] = tag
        info = conn["pageInfo"]
        more = n + 1 < len(pages)
        require(info["hasNextPage"] is more)
        if more:
            after = info["endCursor"]
            require(filled(info, "endCursor") and after not in seen)
            seen.add(after)
    return list(by_id.values())


def observed_embed(owner, mapping):
    blocks = [b for ext in records(owner.get("extensions", []))
              if ext.get("type") == "theme_app_extension" and ext.get("handle") == mapping["extension"]
              for b in records(ext["activations"]) if b.get("handle") == mapping["embed"]]
    if len(blocks) != 1:
        return "unconfirmed"
    block = blocks[0]
    if block.get("target") not in ("body", "head", "compliance_head"):
        return "not_embed"
    if block.get("status") in ("available", "unavailable"):
        return block["status"]
    if block.get("status") != "active":
        return "unconfirmed"
    places = records(block.get("activations", []))
    gid = "gid://shopify/OnlineStoreTheme/" + str(owner["themeId"])
    if len(places) != 1 or places[0].get("target") != "theme" or places[0].get("themeId") != gid:
        return "theme_unverified"
    return "active"


def assess(owner, mapping, samples):
    matches = [s for s in samples if s.get("app") == owner["app"] and
               all(s.get(k) == owner[k] for k in SNAPSHOT) and
               all(s.get(k) == mapping[k] for k in BINDING)]
    if len(matches) != 1:
        return "need_unique_sample", "match app tag theme template and capture"
    s = matches[0]
    if s.get("eligible") is not True:
        return "eligibility_unknown", "use an eligible synthetic product"
    if s.get("legacyWithheld") is not True:
        return "mixed_loaders", "repeat in an isolated embed-only fixture"
    counts = [s[k] for k in ("slots", "widgets", "visible", "inSlot")]
    require(all(type(x) is int and x >= 0 for x in counts))
    slots, widgets, visible, inside = counts
    require(inside <= visible <= widgets and (slots > 0 or inside == 0))
    if slots > 1 or widgets > 1:
        return "multiple", "check repeated mounts or widget instances"
    if not slots:
        return "missing_slot", "compare the embed mount ID with the product template"
    if not widgets:
        return "missing_widget", "check feature configuration and render timing"
    if not visible:
        return "hidden", "check visibility and theme styles"
    if not inside:
        return "misplaced", "check product template placement"
    return "one_in_slot", "record sample only and recheck on theme change"


def reconcile(report, owners, samples):
    rows = source_rows(report)
    records(owners)
    records(samples)
    if not rows:
        return [(0, "", "no_observations", "unknown", "unknown", "agency", "confirm coverage separately")]
    theme = report["shopify"].get("themeId")
    if not numeric_id(theme):
        return [(i, "", "unknown", "unknown", "unknown", "agency", "confirm published theme identity")
                for i in range(1, len(rows)+1)]
    index, apps = {}, set()
    for number, owner in enumerate(owners, 1):
        require(filled(owner, "app") and owner["app"] not in apps)
        apps.add(owner["app"])
        require(owner["targetDomain"] == report["targetDomain"] and owner["scannedAt"] == report["scannedAt"])
        require(str(owner["themeId"]) == str(theme))
        for tag in tags(owner["pages"]):
            index.setdefault(tag["src"], []).append((number, owner, tag))
    results = []
    for i, row in enumerate(rows, 1):
        candidates = index.get(row["normalizedUrl"], [])
        if len(candidates) != 1:
            state = "ambiguous" if candidates else ("no_exact_match" if owners else "unresolved")
            results.append((i, "", state, "unknown", "unknown", "agency", "request creator-scoped evidence"))
            continue
        number, owner, tag = candidates[0]
        if tag["displayScope"] != "ONLINE_STORE":
            results.append((i, number, "scope_review", "unknown", "unknown", "app", "review display scope separately"))
            continue
        mappings = [m for m in records(owner.get("mapping", [])) if m.get("tagId") == tag["id"]]
        if len(mappings) != 1 or not filled(mappings[0], *BINDING):
            results.append((i, number, "exact_match", "unknown", "unknown", "app", "confirm a single feature mapping"))
            continue
        mapping = mappings[0]
        status = observed_embed(owner, mapping)
        if status != "active":
            results.append((i, number, "exact_match", status, "unknown", "app", "verify published embed and merchant choice"))
            continue
        state, action = assess(owner, mapping, samples)
        results.append((i, number, "exact_match", status, state, "agency" if state == "one_in_slot" else "theme_QA", action))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report")
    parser.add_argument("owners", nargs="?")
    parser.add_argument("samples", nargs="?")
    parser.add_argument("case", nargs="?")
    args = parser.parse_args()
    try:
        require(bool(args.samples) == bool(args.case))
        sample = load(args.samples)[args.case] if args.samples else []
        result = reconcile(load(args.report), load(args.owners) if args.owners else [],
                           [sample] if isinstance(sample, dict) else sample)
    except (ValueError, AttributeError, KeyError, TypeError, OSError, RecursionError, OverflowError):
        print("HOLD: incomplete, incompatible or mixed evidence. Check capture and cursor chain.", file=sys.stderr)
        return 2
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(COLUMNS)
    writer.writerows(result)
    return 0 if all(r[4] == "one_in_slot" for r in result) else 1


if __name__ == "__main__":
    sys.exit(main())

"""Offline regression checks. Pass --browser for a fresh local Chrome replay, or supply a dumped DOM file."""
import copy
import csv
import html
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest

import handoff as h

HERE = Path(__file__).resolve().parent
REPORT, OWNERS, OTHER, SAMPLES = [h.load(HERE / name) for name in
    ["report.json", "owners.json", "other-app.json", "samples.json"]]
COUNTS = {"overlap": (0, 1, 1, 0), "broken": (0, 0, 0, 0), "fixed": (1, 1, 1, 1),
          "duplicate": (1, 2, 2, 2), "hidden": (1, 1, 0, 0), "misplaced": (1, 1, 1, 0)}
OUTCOMES = {"overlap": "mixed_loaders", "broken": "missing_slot", "fixed": "one_in_slot",
            "duplicate": "multiple", "hidden": "hidden", "misplaced": "misplaced"}


def check_dom(path):
    doc = Path(path).read_text(encoding="utf-8")
    if not doc.rstrip().endswith("</html>"):
        raise ValueError("Incomplete browser output")
    body = re.findall(r'<pre id="measurements">(.*?)</pre>', doc, re.S)
    if len(body) != 1 or json.loads(html.unescape(body[0]), object_pairs_hook=h.distinct) != SAMPLES:
        raise ValueError("Browser output differs from samples")
    print("Browser replay matches all six samples", flush=True)


def local_browser():
    # A separate disposable profile. Only the bundled synthetic fixture is opened.
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as scratch:
        path = Path(scratch) / "dom.txt"
        cmd = ["google-chrome", "--headless", "--disable-background-networking",
               "--disable-sync", "--no-first-run", "--no-default-browser-check",
               "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-component-update",
               "--disable-gpu", "--disable-extensions", "--user-data-dir=" + scratch + "/profile",
               "--dump-dom", (HERE / "replay.html").as_uri()]
        with path.open("w", encoding="utf-8") as out:
            proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.DEVNULL, start_new_session=True)
            try:
                for _ in range(150):
                    if proc.poll() is not None or path.read_bytes().rstrip().endswith(b"</html>"):
                        break
                    time.sleep(0.1)
                check_dom(path)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def run_case(*files):
    result = subprocess.run([sys.executable, "-B", "handoff.py", "report.json", *files],
                            cwd=HERE, capture_output=True, text=True, timeout=5)
    return result.returncode, result.stdout, result.stderr


def replay():
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("case", "exit", *h.COLUMNS))
    cases = [("report_only",), ("other_app", "other-app.json"), ("app_only", "owners.json")]
    cases += [(k, "owners.json", "samples.json", k) for k in COUNTS]
    for name, *args in cases:
        code, out, err = run_case(*args)
        header, row = list(csv.reader(io.StringIO(out)))
        if err or header != list(h.COLUMNS) or code != (0 if name == "fixed" else 1):
            raise ValueError("Unexpected CLI result")
        writer.writerow((name, code, *row))
    return output.getvalue()


class Cases(unittest.TestCase):
    def setUp(self):
        self.report, self.owners, self.sample = copy.deepcopy((REPORT, OWNERS, SAMPLES["fixed"]))
        self.owner = self.owners[0]
        self.pages = self.owner["pages"]
        self.block = self.owner["extensions"][0]["activations"][0]
        self.row = self.report["thirdPartyScripts"][0]

    def result(self):
        return h.reconcile(self.report, self.owners, [self.sample])[0]

    def test_browser_counts_and_decisions(self):
        self.assertEqual(set(COUNTS), set(SAMPLES))
        for case, expected in COUNTS.items():
            with self.subTest(case=case):
                self.sample = SAMPLES[case]
                self.assertEqual(tuple(self.sample[k] for k in ("slots", "widgets", "visible", "inSlot")), expected)
                self.assertEqual(self.result()[4], OUTCOMES[case])

    def test_unrelated_app_empty_is_inconclusive(self):
        self.assertEqual(h.reconcile(REPORT, OTHER, [self.sample])[0][2], "no_exact_match")
        self.assertEqual(h.reconcile(REPORT, OTHER + OWNERS, [self.sample])[0][1:5],
                         (2, "exact_match", "active", "one_in_slot"))

    def test_same_host_path_other_query(self):
        self.row["normalizedUrl"] = "https://static.invalid/load.js?slot=different"
        self.assertEqual(self.result()[2], "no_exact_match")

    def test_ambiguous_exact_match(self):
        another = copy.deepcopy(self.owner)
        another["app"] = "app-c"
        another["pages"][1]["data"]["scriptTags"]["edges"][0]["node"]["id"] += "1"
        self.owners.append(another)
        self.assertEqual(self.result()[2], "ambiguous")

    def test_multirow_alignment(self):
        new = dict(self.row, normalizedUrl="https://static.invalid/load.js?slot=timer")
        self.report["thirdPartyScripts"].insert(0, new)
        self.report["summary"]["thirdPartyAtRiskCount"] = 2
        result = h.reconcile(self.report, self.owners, [self.sample])
        self.assertEqual([(r[0], r[4]) for r in result], [(1, "unknown"), (2, "one_in_slot")])

    def test_omitted_page(self):
        self.pages.pop()
        self.assertRaises(ValueError, self.result)

    def test_cursor_gap(self):
        self.pages[1]["after"] = "skipped"
        self.assertRaises(ValueError, self.result)

    def test_partial_graphql_data(self):
        self.pages[0]["errors"] = [{"message": "Example only"}]
        self.assertRaises(ValueError, self.result)

    def test_wrong_scope(self):
        for value in ("ORDER_STATUS", "ALL", "OTHER"):
            self.pages[1]["data"]["scriptTags"]["edges"][0]["node"]["displayScope"] = value
            self.assertEqual(self.result()[2], "scope_review")

    def test_section_is_not_embed(self):
        self.block["target"] = "section"
        self.assertEqual(self.result()[3], "not_embed")

    def test_wrong_handle_and_unavailable(self):
        for value in ("available", "unavailable"):
            self.block["status"] = value
            self.assertEqual(self.result()[3:5], (value, "unknown"))
        self.block.update(status="active", handle="timer")
        self.assertEqual(self.result()[3], "unconfirmed")

    def test_wrong_theme_gid_or_missing_placement(self):
        for value in ("701", "gid://shopify/OnlineStoreTheme/702", "gid://shopify/Product/701"):
            self.block["activations"][0]["themeId"] = value
            self.assertEqual(self.result()[3], "theme_unverified")
        self.block["activations"] = []
        self.assertEqual(self.result()[3], "theme_unverified")

    def test_wrong_capture(self):
        for key in h.SNAPSHOT:
            with self.subTest(key=key):
                self.owner[key] = "different"
                self.assertRaises(ValueError, self.result)
                self.owner[key] = OWNERS[0][key]

    def test_stale_or_wrong_sample(self):
        for key in (*h.BINDING, *h.SNAPSHOT, "app"):
            self.sample[key] = "different"
            self.assertEqual(self.result()[4], "need_unique_sample")
            self.sample[key] = SAMPLES["fixed"][key]

    def test_multiple_samples(self):
        self.assertEqual(h.reconcile(REPORT, OWNERS, [self.sample] * 2)[0][4], "need_unique_sample")

    def test_missing_feature_link(self):
        self.owner["mapping"] = []
        self.assertEqual(self.result()[3:5], ("unknown", "unknown"))

    def test_malformed_counts(self):
        for value in (-1, True, 1.0, 2):
            self.sample["inSlot"] = value
            self.assertRaises(ValueError, self.result)

    def test_ineligible_case(self):
        self.sample["eligible"] = False
        self.assertEqual(self.result()[4], "eligibility_unknown")

    def test_no_rows_is_not_clean(self):
        self.report["thirdPartyScripts"] = []
        self.report["summary"]["thirdPartyAtRiskCount"] = 0
        self.assertEqual(self.result()[2], "no_observations")

    def test_unknown_theme(self):
        self.report["shopify"]["themeId"] = None
        self.assertEqual(self.result()[4], "unknown")

    def test_blocked_report(self):
        self.report["fetch"]["blockedReason"] = "gate"
        self.assertRaises(ValueError, self.result)

    def test_republish_and_new_template(self):
        self.report["scannedAt"] = self.owner["scannedAt"] = "2027-01-04T09:15:00.000Z"
        self.report["shopify"]["themeId"] = self.owner["themeId"] = "702"
        self.block["activations"][0]["themeId"] = "gid://shopify/OnlineStoreTheme/702"
        self.owner["mapping"][0].update(template="product.alternate", mountId="alternate_mount")
        self.assertEqual(self.result()[4], "need_unique_sample")
        self.sample.update(themeId="702", scannedAt=self.owner["scannedAt"],
                           template="product.alternate", mountId="alternate_mount")
        self.assertEqual(self.result()[4], "one_in_slot")

    def test_missing_widget_or_double_slot(self):
        self.sample.update(widgets=0, visible=0, inSlot=0)
        self.assertEqual(self.result()[4], "missing_widget")
        self.sample["slots"] = 2
        self.assertEqual(self.result()[4], "multiple")

    def test_no_cross_app_join(self):
        self.owner.pop("extensions")
        second = copy.deepcopy(OTHER[0])
        second["extensions"] = OWNERS[0]["extensions"]
        self.owners.append(second)
        self.assertEqual(self.result()[3], "unconfirmed")

    def test_exact_src_filtered_page(self):
        self.pages.pop(0)
        self.pages[0]["after"] = None
        self.assertEqual(self.result()[4], "one_in_slot")

    def test_redacted_results(self):
        self.row["vendor"] = "sensitive-placeholder"
        line = repr(self.result())
        for s in ("sensitive-placeholder", ".invalid", "app-a", "gid:", "slot=", "offer_slot1"):
            self.assertNotIn(s, line)

    def test_invalid_cli_no_ticket(self):
        code, out, err = run_case("owners.json", "samples.json", "unspecified")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("HOLD", err)

    def test_compare_csv_readback(self):
        self.assertEqual(replay(), (HERE / "replay.csv").read_text(encoding="utf-8"))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        arg = sys.argv.pop()
        if arg == "--browser":
            local_browser()
        else:
            check_dom(arg)
    unittest.main()

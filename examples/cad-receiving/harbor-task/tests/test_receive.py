#!/usr/bin/env python3
"""Score receive.py against hand-written expected decisions."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path



TESTS = Path(os.environ.get("HARBOR_TESTS", "/tests"))
if not TESTS.is_dir():
    TESTS = Path(__file__).resolve().parent

HIDDEN = Path(os.environ.get("HARBOR_HIDDEN", str(TESTS / "hidden")))
EXPECTED = TESTS / "expected.json"
RECEIVE = Path(os.environ.get("HARBOR_RECEIVE", "/app/receive.py"))
REWARD = Path(os.environ.get("HARBOR_REWARD", "/logs/verifier/reward.txt"))
DETAILS = Path(os.environ.get("HARBOR_DETAILS", "/logs/verifier/details.json"))


def _tree_hashes(root: Path) -> dict[str, str]:
    out = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            out[str(path.relative_to(root))] = digest
    return out


def _write_reward(value: float, details: dict) -> None:
    REWARD.parent.mkdir(parents=True, exist_ok=True)
    REWARD.write_text(f"{value}\n", encoding="utf-8")
    DETAILS.write_text(json.dumps(details, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    details: dict = {"reward": 0.0, "errors": [], "rows": []}
    if not RECEIVE.is_file():
        details["errors"].append("missing /app/receive.py")
        _write_reward(0.0, details)
        return 0

    if not (HIDDEN / "queue.json").is_file():
        subprocess.check_call(
            [sys.executable, str(TESTS / "generate_fixtures.py"), str(HIDDEN)]
        )

    before = _tree_hashes(HIDDEN)
    proc = subprocess.run(
        [sys.executable, str(RECEIVE), str(HIDDEN)],
        check=False,
        capture_output=True,
        text=True,
    )
    after = _tree_hashes(HIDDEN)
    details["exit_code"] = proc.returncode
    details["stderr"] = proc.stderr[-2000:]

    if proc.returncode != 0:
        details["errors"].append("receive.py did not exit 0")
    if before != after:
        details["errors"].append("input files were modified")

    stdout = proc.stdout.strip()
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        details["errors"].append("stdout is not a single JSON object")
        payload = None

    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    wanted = expected["decisions"]
    got_rows = []
    if isinstance(payload, dict) and isinstance(payload.get("decisions"), list):
        got_rows = payload["decisions"]
    else:
        details["errors"].append("missing decisions list")

    if len(got_rows) != len(wanted):
        details["errors"].append(
            f"expected {len(wanted)} rows, got {len(got_rows)}"
        )

    matched = 0
    for index, want in enumerate(wanted):
        row = {"index": index, "delivery": want["delivery"], "ok": False}
        if index < len(got_rows) and isinstance(got_rows[index], dict):
            got = got_rows[index]
            row["got_status"] = got.get("status")
            row["got_release"] = got.get("release")
            row["want_status"] = want["status"]
            row["want_release"] = want["release"]
            if (
                got.get("delivery") == want["delivery"]
                and got.get("status") == want["status"]
                and got.get("release") is want["release"]
            ):
                row["ok"] = True
                matched += 1
        details["rows"].append(row)

    details["matched"] = matched
    details["total"] = len(wanted)
    if not details["errors"] and matched == len(wanted):
        details["reward"] = 1.0
    _write_reward(details["reward"], details)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

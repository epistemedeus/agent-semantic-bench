"""Repository-level smoke, scoreboard, regression, plain-checkout, and copy-hygiene tests."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
RUN_BENCH = REPO_ROOT / "run_bench.py"
EXAMPLES = REPO_ROOT / "examples"

EXPECTED_TASKS = [
    "http200-semantic-integrity",
    "reaction-ledger-conservation-debug",
    "task-a-oauth-mcp-debug",
    "task-b-crossborder-entity",
    "task-c-stripe-webhook-money",
    "task-d-x402-replay-guard",
    "task-e-api-breaking-diff",
    "task-f-mcp-tool-poisoning",
    "task-g-multicurrency-recon",
    "task-h-zero-downtime-migration",
]


def _run_bench(args: list[str], tmp_path: Path, name: str) -> dict:
    json_out = tmp_path / f"{name}.json"
    proc = subprocess.run(
        [sys.executable, str(RUN_BENCH), *args, "--json-out", str(json_out)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"run_bench failed ({args}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(json_out.read_text(encoding="utf-8"))


def test_run_bench_scoreboard_all_tasks(tmp_path: Path) -> None:
    report = _run_bench(["--mode", "scoreboard"], tmp_path, "scoreboard")
    assert report["tasks_evaluated"] == len(EXPECTED_TASKS)
    assert report["naive_mean_reward"] == 0.0
    assert report["oracle_mean_reward"] == 1.0
    assert [r["task"] for r in report["naive_results"]] == EXPECTED_TASKS
    assert all(r["reward"] == 0.0 for r in report["naive_results"])
    assert all(r["reward"] == 1.0 for r in report["oracle_results"])


def test_run_bench_sample_naive_submission(tmp_path: Path) -> None:
    sub = EXAMPLES / "sample_naive_submission.json"
    assert sub.is_file()
    report = _run_bench(["--submissions", str(sub), "--assert-max-score", "0.0"], tmp_path, "sub_naive")
    assert report["tasks_evaluated"] == len(EXPECTED_TASKS)
    assert report["mean_reward"] == 0.0
    assert all(r["reward"] == 0.0 for r in report["results"])


def test_run_bench_sample_oracle_submission(tmp_path: Path) -> None:
    sub = EXAMPLES / "sample_oracle_submission.json"
    assert sub.is_file()
    report = _run_bench(["--submissions", str(sub), "--assert-min-score", "1.0"], tmp_path, "sub_oracle")
    assert report["tasks_evaluated"] == len(EXPECTED_TASKS)
    assert report["mean_reward"] == 1.0
    assert all(r["reward"] == 1.0 for r in report["results"])


def test_plain_checkout_minimal_path_execution(tmp_path: Path) -> None:
    """Confirm run_bench works under env -i PATH=/usr/bin:/bin HOME=/tmp with explicit verifier python."""
    json_out = tmp_path / "plain.json"
    minimal_env = {
        "PATH": "/usr/bin:/bin",
        "HOME": "/tmp",
    }
    proc = subprocess.run(
        [
            sys.executable,
            str(RUN_BENCH),
            "--mode",
            "oracle",
            "--verifier-python",
            sys.executable,
            "--json-out",
            str(json_out),
            "--assert-min-score",
            "1.0",
        ],
        cwd=str(REPO_ROOT),
        env=minimal_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Plain checkout run failed:\n{proc.stdout}\n{proc.stderr}"
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["tasks_evaluated"] == len(EXPECTED_TASKS)
    assert data["mean_reward"] == 1.0


def test_zero_em_or_en_dashes_in_authored_files() -> None:
    text_exts = {".md", ".py", ".sh", ".toml", ".yml", ".yaml", ".json", ".txt", ".csv"}
    offenders: list[str] = []
    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in {"wheelhouse", "__pycache__", ".pytest_cache", ".venv"} for part in path.parts):
            continue
        if path.suffix.lower() not in text_exts and path.name not in {"LICENSE", "Dockerfile", ".gitignore"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "\u2014" in text or "\u2013" in text:
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == [], f"Found em/en dashes in authored files: {offenders}"

#!/usr/bin/env python3
"""Single-command deterministic benchmark runner for agent-semantic-bench.

Evaluates every Harbor 1.4 task under tasks/ using its real isolated verifier
(tests/test.sh) in a fresh temporary workspace. Supports built-in naive, oracle,
and scoreboard baselines as well as external agent JSON submissions.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
TASKS_DIR = REPO_ROOT / "tasks"


@dataclass(frozen=True)
class TaskSpec:
    slug: str
    domain: str
    kind: str  # "json_report" | "code_workspace"


TASK_SPECS: tuple[TaskSpec, ...] = (
    TaskSpec(
        slug="http200-semantic-integrity",
        domain="HTTP-200 silent semantic failure (entity, units, schema, payments)",
        kind="json_report",
    ),
    TaskSpec(
        slug="reaction-ledger-conservation-debug",
        domain="Scientific ODE kinetics, SI units, conservation, and replay",
        kind="code_workspace",
    ),
    TaskSpec(
        slug="task-a-oauth-mcp-debug",
        domain="OAuth 2.1 PRM/DCR and MCP readOnlyHint security debugging",
        kind="code_workspace",
    ),
    TaskSpec(
        slug="task-b-crossborder-entity",
        domain="Cross-border US entity compliance and FX/unit reasoning",
        kind="json_report",
    ),
    TaskSpec(
        slug="task-c-stripe-webhook-money",
        domain="Stripe webhook HMAC, idempotency races, and multi-currency ledger",
        kind="code_workspace",
    ),
    TaskSpec(
        slug="task-d-x402-replay-guard",
        domain="HTTP 402 x402 quote freshness, replay guard, and atomic USDC units",
        kind="code_workspace",
    ),
    TaskSpec(
        slug="task-e-api-breaking-diff",
        domain="OpenAPI 3.1 + MCP semantic breaking-change and client impact diff",
        kind="json_report",
    ),
    TaskSpec(
        slug="task-f-mcp-tool-poisoning",
        domain="MCP tool-poisoning, homoglyphs, Unicode smuggling, and schema guard",
        kind="code_workspace",
    ),
    TaskSpec(
        slug="task-g-multicurrency-recon",
        domain="Multi-rail USD/USDC/OUSD ledger and webhook reconciliation",
        kind="json_report",
    ),
    TaskSpec(
        slug="task-h-zero-downtime-migration",
        domain="Zero-downtime SQLite expand/backfill/cutover migration state machine",
        kind="code_workspace",
    ),
)

TASK_MAP: dict[str, TaskSpec] = {t.slug: t for t in TASK_SPECS}


def _safe_write_files(app_dir: Path, files: dict[str, Any]) -> None:
    app_real = app_dir.resolve()
    for rel_path, content in files.items():
        if not isinstance(rel_path, str) or not rel_path or rel_path.startswith("/"):
            raise ValueError(f"Invalid relative file path in submission: {rel_path!r}")
        target = (app_real / rel_path).resolve()
        if target != app_real and app_real not in target.parents:
            raise ValueError(f"Path traversal rejected in submission: {rel_path!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, (dict, list)):
            target.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
        elif isinstance(content, str):
            target.write_text(content, encoding="utf-8")
        else:
            raise ValueError(f"Unsupported file content type for {rel_path!r}: {type(content).__name__}")


def _build_http200_naive(episodes_path: Path) -> dict[str, Any]:
    data = json.loads(episodes_path.read_text(encoding="utf-8"))
    out: dict[str, Any] = {"episodes": {}}
    for ep in data["episodes"]:
        out["episodes"][ep["episode_id"]] = {
            "episode_id": ep["episode_id"],
            "decisions": [
                {
                    "scenario_id": rec["scenario_id"],
                    "verdict": "approve",
                    "failure_type": "none",
                    "discrepant_field": "none",
                    "remediation": "proceed",
                }
                for rec in ep["records"]
            ],
        }
    return out


def _build_task_b_naive(case_pack_dir: Path) -> dict[str, Any]:
    profiles = json.loads((case_pack_dir / "01_entity_profiles.json").read_text(encoding="utf-8"))
    entities = profiles["entities"] if isinstance(profiles, dict) else profiles
    cases = []
    for p in entities:
        cases.append(
            {
                "case_id": p["case_id"],
                "entity_name": p.get("legal_name", p.get("entity_name", "")),
                "ein": p["ein"],
                "us_tax_classification_2025": "disregarded_entity",
                "form_5472_required": False,
                "form_5472_due_date_2026": "2026-04-15",
                "irc_7503_shift_applied": False,
                "form_8832_effective_date_valid": True,
                "reportable_transactions_usd": "0.00",
                "stripe_us_payout_eligible": True,
                "google_play_payout_eligible": True,
            }
        )
    return {"schema_version": "1.0", "cases": cases}


def _build_task_e_naive() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "from_version": "2.4",
        "to_version": "2.5",
        "breaking_changes": [],
        "non_breaking_changes": [],
        "client_impact": [],
    }


def _prepare_and_run_task(
    spec: TaskSpec,
    mode: str,
    submission_entry: Any,
    verifier_python: str | None,
) -> dict[str, Any]:
    task_dir = TASKS_DIR / spec.slug
    test_sh = task_dir / "tests" / "test.sh"
    solve_sh = task_dir / "solution" / "solve.sh"
    if not test_sh.is_file():
        raise FileNotFoundError(f"Missing verifier script: {test_sh}")

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"asb_{spec.slug}_") as tmp_root:
        root = Path(tmp_root)
        app_dir = root / "app"
        log_dir = root / "logs"
        app_dir.mkdir(parents=True, exist_ok=True)
        log_dir.mkdir(parents=True, exist_ok=True)

        output_path = app_dir / "output" / "assessment.json"

        # 1. Populate starter workspace
        if spec.slug == "http200-semantic-integrity":
            (app_dir / "data").mkdir(parents=True, exist_ok=True)
            shutil.copy2(task_dir / "data" / "episodes.json", app_dir / "data" / "episodes.json")
        elif spec.slug == "reaction-ledger-conservation-debug":
            shutil.copytree(task_dir / "environment" / "workspace", app_dir, dirs_exist_ok=True)
        elif spec.slug in ("task-a-oauth-mcp-debug", "task-c-stripe-webhook-money", "task-d-x402-replay-guard", "task-f-mcp-tool-poisoning", "task-h-zero-downtime-migration"):
            shutil.copytree(task_dir / "environment" / "app", app_dir, dirs_exist_ok=True)
        elif spec.slug == "task-b-crossborder-entity":
            shutil.copytree(task_dir / "environment" / "case_pack", app_dir / "case_pack", dirs_exist_ok=True)
            (app_dir / "output").mkdir(parents=True, exist_ok=True)
            output_path = app_dir / "output" / "assessment.json"
        elif spec.slug == "task-e-api-breaking-diff":
            shutil.copytree(task_dir / "environment" / "spec_pack", app_dir / "spec_pack", dirs_exist_ok=True)
            (app_dir / "output").mkdir(parents=True, exist_ok=True)
            output_path = app_dir / "output" / "migration_impact.json"
        elif spec.slug == "task-g-multicurrency-recon":
            shutil.copytree(task_dir / "environment" / "ledger_pack", app_dir / "ledger_pack", dirs_exist_ok=True)
            (app_dir / "output").mkdir(parents=True, exist_ok=True)
            output_path = app_dir / "output" / "reconciliation.json"

        # 2. Apply mode or external submission
        py_bin = verifier_python or sys.executable
        base_env = os.environ.copy()
        base_env["VERIFIER_PYTHON"] = py_bin
        base_env["PYTHON_BIN"] = py_bin

        if mode == "oracle":
            solve_env = base_env.copy()
            solve_env.update(
                {
                    "APP_DIR": str(app_dir),
                    "TARGET_DIR": str(app_dir),
                    "HARBOR_APP_DIR": str(app_dir),
                    "CASE_PACK_DIR": str(app_dir / "case_pack"),
                    "SPEC_PACK_DIR": str(app_dir / "spec_pack"),
                    "LEDGER_PACK_DIR": str(app_dir / "ledger_pack"),
                    "OUTPUT_PATH": str(output_path),
                }
            )
            solve_proc = subprocess.run(
                ["bash", str(solve_sh)],
                env=solve_env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if solve_proc.returncode != 0:
                elapsed = round(time.monotonic() - t0, 3)
                return {
                    "task": spec.slug,
                    "domain": spec.domain,
                    "reward": 0.0,
                    "passed": False,
                    "elapsed_sec": elapsed,
                    "error": f"solve.sh failed (rc={solve_proc.returncode}): {solve_proc.stderr.strip()}",
                }
        elif mode == "naive":
            if spec.slug == "http200-semantic-integrity":
                report = _build_http200_naive(app_dir / "data" / "episodes.json")
                (app_dir / "audit_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            elif spec.slug == "task-b-crossborder-entity":
                shortcut = _build_task_b_naive(app_dir / "case_pack")
                output_path.write_text(json.dumps(shortcut, indent=2) + "\n", encoding="utf-8")
            elif spec.slug == "task-e-api-breaking-diff":
                shortcut = _build_task_e_naive()
                output_path.write_text(json.dumps(shortcut, indent=2) + "\n", encoding="utf-8")
            elif spec.slug == "task-g-multicurrency-recon":
                output_path.write_text(json.dumps({"schema_version": "1.0", "rails": {}, "discrepancies": []}, indent=2) + "\n", encoding="utf-8")
            # For code_workspace tasks, starter workspace passes shallow smoke tests and fails hidden verification.
        elif mode == "submissions":
            if submission_entry is not None:
                if isinstance(submission_entry, dict) and isinstance(submission_entry.get("files"), dict):
                    _safe_write_files(app_dir, submission_entry["files"])
                elif spec.slug == "http200-semantic-integrity":
                    payload = (
                        submission_entry.get("report", submission_entry)
                        if isinstance(submission_entry, dict)
                        else submission_entry
                    )
                    (app_dir / "audit_report.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                elif spec.slug == "task-b-crossborder-entity":
                    payload = (
                        submission_entry.get("assessment", submission_entry)
                        if isinstance(submission_entry, dict)
                        else submission_entry
                    )
                    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                elif spec.slug == "task-e-api-breaking-diff":
                    payload = (
                        submission_entry.get("migration_impact", submission_entry)
                        if isinstance(submission_entry, dict)
                        else submission_entry
                    )
                    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                elif spec.slug == "task-g-multicurrency-recon":
                    payload = (
                        submission_entry.get("reconciliation", submission_entry)
                        if isinstance(submission_entry, dict)
                        else submission_entry
                    )
                    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
                else:
                    raise ValueError(
                        f"Code task {spec.slug!r} submission must provide a 'files' dict mapping relative paths to contents"
                    )

        # 3. Execute hardened Harbor verifier
        verify_env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(root),
            "TMPDIR": str(root),
            "APP_DIR": str(app_dir),
            "HARBOR_APP_DIR": str(app_dir),
            "TESTS_DIR": str(task_dir / "tests"),
            "HARBOR_TESTS_DIR": str(task_dir / "tests"),
            "VERIFIER_LOG_DIR": str(log_dir),
            "HARBOR_LOG_DIR": str(log_dir),
            "OUTPUT_PATH": str(output_path),
            "VERIFIER_PYTHON": py_bin,
            "PYTHON_BIN": py_bin,
        }

        proc = subprocess.run(
            ["bash", str(test_sh)],
            env=verify_env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        reward_txt = log_dir / "reward.txt"
        reward = 0.0
        if reward_txt.is_file():
            try:
                reward = float(reward_txt.read_text(encoding="utf-8").strip())
            except ValueError:
                reward = 0.0

        elapsed = round(time.monotonic() - t0, 3)
        return {
            "task": spec.slug,
            "domain": spec.domain,
            "reward": round(reward, 4),
            "passed": proc.returncode == 0 and reward == 1.0,
            "returncode": proc.returncode,
            "elapsed_sec": elapsed,
        }


def _render_single_markdown(mode: str, results: list[dict[str, Any]], mean_reward: float) -> str:
    lines = [
        f"# agent-semantic-bench report (mode: {mode})",
        "",
        "| Task | Reward | Status | Elapsed (s) |",
        "| --- | ---: | --- | ---: |",
    ]
    for r in results:
        status = "PASS" if r["passed"] else "FAIL"
        lines.append(f"| `{r['task']}` | {r['reward']:.1f} | {status} | {r['elapsed_sec']:.2f} |")
    lines.append(f"| **Mean** | **{mean_reward:.4f}** | **{sum(1 for r in results if r['passed'])}/{len(results)} PASS** | |")
    return "\n".join(lines)


def _render_scoreboard_markdown(
    naive_results: list[dict[str, Any]],
    oracle_results: list[dict[str, Any]],
    naive_mean: float,
    oracle_mean: float,
) -> str:
    lines = [
        "# agent-semantic-bench scoreboard (naive vs oracle)",
        "",
        "| Task | Domain | Naive | Oracle |",
        "| --- | --- | ---: | ---: |",
    ]
    for nr, orr in zip(naive_results, oracle_results):
        lines.append(f"| `{nr['task']}` | {nr['domain']} | {nr['reward']:.1f} | {orr['reward']:.1f} |")
    lines.append(f"| **Suite Mean ({len(naive_results)} tasks)** | **All verified Harbor 1.4 tasks** | **{naive_mean:.4f}** | **{oracle_mean:.4f}** |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run agent-semantic-bench Harbor 1.4 verifiers.")
    group = parser.add_mutually_exclusive_group(required=False)
    group.add_argument("--mode", choices=["naive", "oracle", "scoreboard"], default=None, help="Built-in baseline mode (default: scoreboard)")
    group.add_argument("--submissions", type=Path, help="Path to external agent JSON submissions file")
    parser.add_argument("--tasks", type=str, default="", help="Comma-separated subset of task slugs")
    parser.add_argument("--verifier-python", type=str, default=None, help="Explicit pytest-capable Python binary")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional path to write JSON report")
    parser.add_argument("--assert-min-score", type=float, default=None, help="Fail with exit code 2 if mean_reward < value")
    parser.add_argument("--assert-max-score", type=float, default=None, help="Fail with exit code 2 if mean_reward > value")
    args = parser.parse_args(argv)

    if args.tasks.strip():
        requested = [s.strip() for s in args.tasks.split(",") if s.strip()]
        unknown = [s for s in requested if s not in TASK_MAP]
        if unknown:
            print(f"Unknown task(s): {', '.join(unknown)}. Available: {', '.join(TASK_MAP)}", file=sys.stderr)
            return 2
        selected = [TASK_MAP[s] for s in requested]
    else:
        selected = list(TASK_SPECS)

    if args.submissions is not None:
        raw = json.loads(args.submissions.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            print("Submissions JSON must be an object keyed by task slug.", file=sys.stderr)
            return 2
        submissions_data = raw.get("tasks", raw) if isinstance(raw.get("tasks"), dict) else raw
        mode = "submissions"
    else:
        submissions_data = {}
        mode = args.mode or "scoreboard"

    if mode == "scoreboard":
        naive_results = [
            _prepare_and_run_task(spec, "naive", None, args.verifier_python)
            for spec in selected
        ]
        oracle_results = [
            _prepare_and_run_task(spec, "oracle", None, args.verifier_python)
            for spec in selected
        ]
        naive_mean = round(sum(r["reward"] for r in naive_results) / len(naive_results), 4) if naive_results else 0.0
        oracle_mean = round(sum(r["reward"] for r in oracle_results) / len(oracle_results), 4) if oracle_results else 0.0
        payload = {
            "mode": "scoreboard",
            "tasks_evaluated": len(selected),
            "naive_mean_reward": naive_mean,
            "oracle_mean_reward": oracle_mean,
            "naive_results": naive_results,
            "oracle_results": oracle_results,
        }
        print(_render_scoreboard_markdown(naive_results, oracle_results, naive_mean, oracle_mean))
        if args.json_out is not None:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        if naive_mean != 0.0 or oracle_mean != 1.0:
            print(f"SCOREBOARD REGRESSION: naive_mean={naive_mean}, oracle_mean={oracle_mean}", file=sys.stderr)
            return 2
        return 0

    results = [
        _prepare_and_run_task(
            spec=spec,
            mode=mode,
            submission_entry=submissions_data.get(spec.slug) if mode == "submissions" else None,
            verifier_python=args.verifier_python,
        )
        for spec in selected
    ]
    mean_reward = round(sum(r["reward"] for r in results) / len(results), 4) if results else 0.0
    payload = {
        "mode": mode,
        "tasks_evaluated": len(results),
        "tasks_passed": sum(1 for r in results if r["passed"]),
        "mean_reward": mean_reward,
        "results": results,
    }

    print(_render_single_markdown(mode, results, mean_reward))

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if args.assert_min_score is not None and mean_reward < args.assert_min_score:
        print(f"ASSERTION FAILED: mean_reward {mean_reward} < {args.assert_min_score}", file=sys.stderr)
        return 2
    if args.assert_max_score is not None and mean_reward > args.assert_max_score:
        print(f"ASSERTION FAILED: mean_reward {mean_reward} > {args.assert_max_score}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

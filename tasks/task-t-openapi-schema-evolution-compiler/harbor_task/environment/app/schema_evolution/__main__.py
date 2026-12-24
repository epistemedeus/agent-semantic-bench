"""CLI entry point for schema_evolution."""

from __future__ import annotations

import argparse
import sys

from .diff_engine import compare_specs
from .loader import SchemaEvolutionError, load_spec
from .report import format_report_json, write_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="schema_evolution",
        description="OpenAPI 3.1 schema evolution and backwards-compatibility compiler.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd in ("compare", "migrate"):
        p = sub.add_parser(cmd, help=f"Run {cmd} on two OpenAPI 3.1 specs")
        p.add_argument("old_spec", help="Path to the baseline OpenAPI 3.1 JSON file")
        p.add_argument("new_spec", help="Path to the candidate OpenAPI 3.1 JSON file")
        p.add_argument("--out", required=True, help="Output JSON report path")
        p.add_argument(
            "--strict-gate",
            action="store_true",
            help="Fail if any object schema omits explicit additionalProperties: false",
        )
        p.add_argument(
            "--allow-breaking",
            action="store_true",
            help="Exit 0 even when breaking changes are detected",
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        return 0 if code == 0 else 1

    try:
        old_doc = load_spec(args.old_spec)
        new_doc = load_spec(args.new_spec)
        report = compare_specs(old_doc, new_doc, strict_gate=args.strict_gate)
        write_report(report, args.out)
        sys.stdout.write(format_report_json(report))
    except SchemaEvolutionError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1

    if not report.compatible and not args.allow_breaking:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

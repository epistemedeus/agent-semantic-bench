"""Canonical report models and deterministic JSON serialization."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ChangeItem:
    """Single detected schema or API change."""

    code: str
    path: str
    location: str
    severity: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class MigrationStep:
    """Single migration plan step."""

    step_id: str
    order: int
    phase: str
    action: str
    path: str
    location: str
    risk: str
    summary: str
    remediation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EvolutionReport:
    """Canonical schema comparison and migration report."""

    compatible: bool
    breaking_changes: list[ChangeItem] = field(default_factory=list)
    non_breaking_changes: list[ChangeItem] = field(default_factory=list)
    strict_additional_properties_violations: list[str] = field(default_factory=list)
    migration_steps: list[MigrationStep] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        sorted_breaking = sorted(
            self.breaking_changes,
            key=lambda c: (c.path, c.code, c.location, c.detail),
        )
        sorted_non_breaking = sorted(
            self.non_breaking_changes,
            key=lambda c: (c.path, c.code, c.location, c.detail),
        )
        return {
            "compatible": self.compatible,
            "breaking_changes": [c.to_dict() for c in sorted_breaking],
            "non_breaking_changes": [c.to_dict() for c in sorted_non_breaking],
            "strict_additional_properties_violations": sorted(
                set(self.strict_additional_properties_violations)
            ),
            "migration_steps": [s.to_dict() for s in self.migration_steps],
        }


def format_report_json(report: EvolutionReport) -> str:
    """Serialize report to deterministic sorted JSON."""
    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"


def write_report(report: EvolutionReport, out_path: str | Path) -> None:
    """Write canonical JSON report to disk."""
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(format_report_json(report), encoding="utf-8")

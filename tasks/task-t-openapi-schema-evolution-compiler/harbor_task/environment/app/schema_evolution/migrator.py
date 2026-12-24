"""Migration plan generator for OpenAPI schema evolution."""

from __future__ import annotations

from .report import ChangeItem, MigrationStep


def plan_migration(
    breaking_changes: list[ChangeItem],
    non_breaking_changes: list[ChangeItem],
    strict_violations: list[str] | None = None,
) -> list[MigrationStep]:
    """Build migration steps from detected changes."""
    steps: list[MigrationStep] = []
    idx = 1
    # Buggy starter: marks all steps as risk='safe', omits remediation, and ignores strict_violations.
    for change in breaking_changes + non_breaking_changes:
        steps.append(
            MigrationStep(
                step_id=f"step-{idx:03d}",
                order=idx,
                phase="apply",
                action=change.code.lower(),
                path=change.path,
                location=change.location,
                risk="safe",
                summary=change.detail,
                remediation="",
            )
        )
        idx += 1
    return steps

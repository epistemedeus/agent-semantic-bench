"""additionalProperties variance checks and strict-gate auditing."""

from __future__ import annotations

from typing import Any, Callable

from .cycles import CycleTracker
from .pointer import format_pointer
from .report import ChangeItem
from .variance import Variance, normalize_types


def effective_additional_properties(schema: dict[str, Any]) -> bool | dict[str, Any]:
    """Return effective additionalProperties value for an object schema."""
    if "additionalProperties" not in schema:
        # Buggy starter: wrongly treats omitted additionalProperties as False (JSON Schema default is True).
        return False
    val = schema["additionalProperties"]
    if isinstance(val, (bool, dict)):
        return val
    return False


def compare_additional_properties(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
    path: str,
    variance: Variance,
    tracker: CycleTracker,
    compare_fn: Callable[..., tuple[list[ChangeItem], list[ChangeItem]]],
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare additionalProperties on object schemas."""
    old_types = normalize_types(old_schema)
    new_types = normalize_types(new_schema)
    if "object" not in old_types or "object" not in new_types:
        return [], []
    old_ap = effective_additional_properties(old_schema)
    new_ap = effective_additional_properties(new_schema)
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []
    if old_ap is True and new_ap is False:
        breaking.append(
            ChangeItem(
                code="ADDITIONAL_PROPERTIES_CHANGED",
                path=f"{path}/additionalProperties",
                location=variance.value,
                severity="breaking",
                detail="additionalProperties changed from true to false",
            )
        )
    return breaking, non_breaking


def check_strict_schemas(doc: dict[str, Any]) -> list[str]:
    """Return JSON Pointer paths of object schemas missing explicit additionalProperties: false."""
    violations: list[str] = []
    # Buggy starter: only checks top-level components.schemas and misses nested objects, arrays, allOf/oneOf/anyOf, and inline path schemas.
    schemas = doc.get("components", {}).get("schemas", {})
    if isinstance(schemas, dict):
        for name in sorted(schemas.keys()):
            schema = schemas[name]
            if isinstance(schema, dict) and "object" in normalize_types(schema):
                if schema.get("additionalProperties") is not False:
                    violations.append(format_pointer(["components", "schemas", name]))
    return sorted(set(violations))

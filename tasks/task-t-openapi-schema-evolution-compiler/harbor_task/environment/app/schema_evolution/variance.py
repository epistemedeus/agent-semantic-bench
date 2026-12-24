"""Schema type, enum, required, and constraint compatibility checks."""

from __future__ import annotations

from enum import Enum
from typing import Any

from .report import ChangeItem


class Variance(str, Enum):
    """Direction of subtyping compatibility."""

    CONTRAVARIANT = "request"
    COVARIANT = "response"


def normalize_types(schema: dict[str, Any]) -> set[str]:
    """Extract normalized JSON Schema 2020-12 type set."""
    raw_type = schema.get("type")
    types: set[str] = set()
    if isinstance(raw_type, str):
        types.add(raw_type)
    elif isinstance(raw_type, list):
        for item in raw_type:
            if isinstance(item, str):
                types.add(item)
    if schema.get("nullable") is True:
        types.add("null")
    if not types and ("properties" in schema or "required" in schema):
        types.add("object")
    if not types and "items" in schema:
        types.add("array")
    return types


def check_type_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare JSON Schema types."""
    old_types = normalize_types(old_schema)
    new_types = normalize_types(new_schema)
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []
    if old_types != new_types and old_types and new_types:
        # Buggy starter: treats any type change as breaking regardless of variance or integer/number/null.
        breaking.append(
            ChangeItem(
                code="TYPE_CHANGED",
                path=path,
                location=variance.value,
                severity="breaking",
                detail=f"Type changed from {sorted(old_types)} to {sorted(new_types)}",
            )
        )
    return breaking, non_breaking


def check_required_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare required property lists."""
    old_req = set(old_schema.get("required", []) or [])
    new_req = set(new_schema.get("required", []) or [])
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []
    # Buggy starter: only checks removed required fields on responses, misses request required additions.
    for prop in sorted(old_req - new_req):
        if variance == Variance.COVARIANT:
            breaking.append(
                ChangeItem(
                    code="RESPONSE_REQUIRED_PROPERTY_REMOVED",
                    path=f"{path}/properties/{prop}",
                    location=variance.value,
                    severity="breaking",
                    detail=f"Required response property '{prop}' is no longer required",
                )
            )
        else:
            non_breaking.append(
                ChangeItem(
                    code="REQUEST_REQUIRED_PROPERTY_REMOVED",
                    path=f"{path}/properties/{prop}",
                    location=variance.value,
                    severity="non_breaking",
                    detail=f"Request property '{prop}' is no longer required",
                )
            )
    for prop in sorted(new_req - old_req):
        non_breaking.append(
            ChangeItem(
                code="REQUIRED_PROPERTY_ADDED",
                path=f"{path}/properties/{prop}",
                location=variance.value,
                severity="non_breaking",
                detail=f"Property '{prop}' marked required",
            )
        )
    return breaking, non_breaking


def check_enum_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare enum sets."""
    old_enum = old_schema.get("enum")
    new_enum = new_schema.get("enum")
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []
    if not isinstance(old_enum, list) or not isinstance(new_enum, list):
        return breaking, non_breaking
    # Buggy starter: flags removed enum values for both request and response, ignores added response enum values.
    for val in old_enum:
        if val not in new_enum:
            breaking.append(
                ChangeItem(
                    code="ENUM_VALUE_REMOVED",
                    path=path,
                    location=variance.value,
                    severity="breaking",
                    detail=f"Enum value {val!r} removed",
                )
            )
    return breaking, non_breaking


def check_constraint_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare numeric, string, and array constraints."""
    # Buggy starter: no constraint variance checks implemented.
    return [], []

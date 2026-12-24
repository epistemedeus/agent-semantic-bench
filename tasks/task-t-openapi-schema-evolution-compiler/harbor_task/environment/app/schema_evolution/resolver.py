"""JSON Schema $ref resolution and allOf composition."""

from __future__ import annotations

from typing import Any

from .pointer import resolve_pointer


def dereference_once(schema: Any, doc: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Resolve a single $ref hop if present."""
    if not isinstance(schema, dict):
        return {}, None
    ref = schema.get("$ref")
    if isinstance(ref, str):
        target = resolve_pointer(doc, ref)
        if isinstance(target, dict):
            # Buggy starter: drops 2020-12 sibling keywords and does not chase chained $ref.
            return dict(target), ref
        return {}, ref
    return dict(schema), None


def merge_all_of(schema: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    """Merge allOf subschemas into a single object representation."""
    branches = schema.get("allOf")
    if not isinstance(branches, list) or not branches:
        return dict(schema)
    merged: dict[str, Any] = {k: v for k, v in schema.items() if k != "allOf"}
    for branch in branches:
        resolved, _ = dereference_once(branch, doc)
        # Buggy starter: overwrites properties and required instead of merging/unioning.
        for key, value in resolved.items():
            merged[key] = value
    return merged


def resolve_schema(schema: Any, doc: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Resolve $ref and allOf for a schema node."""
    resolved, ref = dereference_once(schema, doc)
    if "allOf" in resolved:
        resolved = merge_all_of(resolved, doc)
    return resolved, ref

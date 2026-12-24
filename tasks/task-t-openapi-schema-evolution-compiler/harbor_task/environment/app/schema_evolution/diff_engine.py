"""Core OpenAPI 3.1 schema diff engine."""

from __future__ import annotations

from typing import Any

from .additional_props import check_strict_schemas, compare_additional_properties
from .cycles import CycleTracker
from .loader import iter_operations, validate_spec
from .migrator import plan_migration
from .pointer import escape_token
from .report import ChangeItem, EvolutionReport
from .resolver import resolve_schema
from .unions import compare_unions
from .variance import (
    Variance,
    check_constraint_compatibility,
    check_enum_compatibility,
    check_required_compatibility,
    check_type_compatibility,
)


def compare_schemas(
    old_raw: Any,
    new_raw: Any,
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
    path: str,
    variance: Variance,
    tracker: CycleTracker | None = None,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Recursively compare two JSON Schema nodes under the given variance."""
    trk = tracker or CycleTracker()
    old_schema, old_ref = resolve_schema(old_raw, old_doc)
    new_schema, new_ref = resolve_schema(new_raw, new_doc)

    if trk.should_stop(old_ref, new_ref, variance.value):
        return [], []

    child_trk = trk.enter(old_ref, new_ref, variance.value)
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    for check in (
        check_type_compatibility,
        check_required_compatibility,
        check_enum_compatibility,
        check_constraint_compatibility,
    ):
        b, nb = check(old_schema, new_schema, path, variance)
        breaking.extend(b)
        non_breaking.extend(nb)

    b_ap, nb_ap = compare_additional_properties(
        old_schema, new_schema, old_doc, new_doc, path, variance, child_trk, compare_schemas
    )
    breaking.extend(b_ap)
    non_breaking.extend(nb_ap)

    b_u, nb_u = compare_unions(
        old_schema, new_schema, old_doc, new_doc, path, variance, child_trk, compare_schemas
    )
    breaking.extend(b_u)
    non_breaking.extend(nb_u)

    old_props = old_schema.get("properties")
    new_props = new_schema.get("properties")
    if isinstance(old_props, dict) and isinstance(new_props, dict):
        for prop_name in sorted(set(old_props.keys()) & set(new_props.keys())):
            b_p, nb_p = compare_schemas(
                old_props[prop_name],
                new_props[prop_name],
                old_doc,
                new_doc,
                f"{path}/properties/{escape_token(prop_name)}",
                variance,
                child_trk,
            )
            breaking.extend(b_p)
            non_breaking.extend(nb_p)
        for prop_name in sorted(set(old_props.keys()) - set(new_props.keys())):
            if variance == Variance.COVARIANT and prop_name in (old_schema.get("required") or []):
                breaking.append(
                    ChangeItem(
                        code="RESPONSE_REQUIRED_PROPERTY_REMOVED",
                        path=f"{path}/properties/{escape_token(prop_name)}",
                        location=variance.value,
                        severity="breaking",
                        detail=f"Required response property '{prop_name}' was removed",
                    )
                )
            elif variance == Variance.CONTRAVARIANT:
                non_breaking.append(
                    ChangeItem(
                        code="REQUEST_PROPERTY_REMOVED",
                        path=f"{path}/properties/{escape_token(prop_name)}",
                        location=variance.value,
                        severity="non_breaking",
                        detail=f"Request property '{prop_name}' was removed",
                    )
                )
        for prop_name in sorted(set(new_props.keys()) - set(old_props.keys())):
            non_breaking.append(
                ChangeItem(
                    code="PROPERTY_ADDED",
                    path=f"{path}/properties/{escape_token(prop_name)}",
                    location=variance.value,
                    severity="non_breaking",
                    detail=f"Property '{prop_name}' was added",
                )
            )

    if "items" in old_schema and "items" in new_schema:
        b_i, nb_i = compare_schemas(
            old_schema["items"],
            new_schema["items"],
            old_doc,
            new_doc,
            f"{path}/items",
            variance,
            child_trk,
        )
        breaking.extend(b_i)
        non_breaking.extend(nb_i)

    return breaking, non_breaking


def compare_specs(
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
    strict_gate: bool = False,
) -> EvolutionReport:
    """Compare two OpenAPI 3.1 documents and return a canonical EvolutionReport."""
    validate_spec(old_doc)
    validate_spec(new_doc)

    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    old_ops = iter_operations(old_doc)
    new_ops = iter_operations(new_doc)

    for key in sorted(set(old_ops.keys()) - set(new_ops.keys())):
        path_key, method = key
        breaking.append(
            ChangeItem(
                code="OPERATION_REMOVED",
                path=f"/paths/{escape_token(path_key)}/{method}",
                location="api",
                severity="breaking",
                detail=f"Operation {method.upper()} {path_key} was removed",
            )
        )

    for key in sorted(set(new_ops.keys()) - set(old_ops.keys())):
        path_key, method = key
        non_breaking.append(
            ChangeItem(
                code="OPERATION_ADDED",
                path=f"/paths/{escape_token(path_key)}/{method}",
                location="api",
                severity="non_breaking",
                detail=f"Operation {method.upper()} {path_key} was added",
            )
        )

    for key in sorted(set(old_ops.keys()) & set(new_ops.keys())):
        path_key, method = key
        op_base = f"/paths/{escape_token(path_key)}/{method}"
        old_op = old_ops[key]
        new_op = new_ops[key]

        old_rb = old_op.get("requestBody")
        new_rb = new_op.get("requestBody")
        if isinstance(old_rb, dict) and isinstance(new_rb, dict):
            old_content = old_rb.get("content", {})
            new_content = new_rb.get("content", {})
            for ct in sorted(set(old_content.keys()) & set(new_content.keys())):
                old_s = old_content[ct].get("schema")
                new_s = new_content[ct].get("schema")
                if old_s is not None and new_s is not None:
                    b, nb = compare_schemas(
                        old_s,
                        new_s,
                        old_doc,
                        new_doc,
                        f"{op_base}/requestBody/content/{escape_token(ct)}/schema",
                        Variance.CONTRAVARIANT,
                    )
                    breaking.extend(b)
                    non_breaking.extend(nb)

        old_resps = old_op.get("responses", {})
        new_resps = new_op.get("responses", {})
        if isinstance(old_resps, dict) and isinstance(new_resps, dict):
            for status in sorted(set(old_resps.keys()) & set(new_resps.keys())):
                old_content = (old_resps[status] or {}).get("content", {})
                new_content = (new_resps[status] or {}).get("content", {})
                for ct in sorted(set(old_content.keys()) & set(new_content.keys())):
                    old_s = old_content[ct].get("schema")
                    new_s = new_content[ct].get("schema")
                    if old_s is not None and new_s is not None:
                        b, nb = compare_schemas(
                            old_s,
                            new_s,
                            old_doc,
                            new_doc,
                            f"{op_base}/responses/{escape_token(str(status))}/content/{escape_token(ct)}/schema",
                            Variance.COVARIANT,
                        )
                        breaking.extend(b)
                        non_breaking.extend(nb)

    strict_violations = check_strict_schemas(new_doc)
    if strict_gate:
        for vpath in strict_violations:
            breaking.append(
                ChangeItem(
                    code="STRICT_ADDITIONAL_PROPERTIES_VIOLATION",
                    path=vpath,
                    location="schema",
                    severity="breaking",
                    detail=f"Object schema at {vpath} must explicitly set additionalProperties: false",
                )
            )

    steps = plan_migration(breaking, non_breaking, strict_violations)
    return EvolutionReport(
        compatible=len(breaking) == 0,
        breaking_changes=breaking,
        non_breaking_changes=non_breaking,
        strict_additional_properties_violations=strict_violations,
        migration_steps=steps,
    )

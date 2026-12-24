#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/app}"
PKG="${APP_DIR}/schema_evolution"

if [ ! -d "${PKG}" ]; then
  echo "schema_evolution package not found at ${PKG}" >&2
  exit 1
fi

cat > "${PKG}/pointer.py" <<'PY'
"""RFC 6901 JSON Pointer parsing, URI fragment decoding, and lookup."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote

from .loader import SchemaEvolutionError

_ARRAY_INDEX_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")


class UnresolvableRefError(SchemaEvolutionError):
    """Raised when a local JSON Pointer $ref cannot be resolved."""


def escape_token(token: str) -> str:
    """Escape a JSON Pointer token per RFC 6901."""
    return token.replace("~", "~0").replace("/", "~1")


def unescape_token(token: str) -> str:
    """Unescape a JSON Pointer token per RFC 6901 (~1 before ~0)."""
    return token.replace("~1", "/").replace("~0", "~")


def parse_pointer(ref: str) -> list[str]:
    """Parse a local JSON Pointer or RFC 6901 Section 6 URI fragment pointer."""
    if not isinstance(ref, str):
        raise UnresolvableRefError(f"Non-string $ref: {ref!r}")
    if ref == "" or ref == "#":
        return []
    is_fragment = ref.startswith("#")
    pointer = ref[1:] if is_fragment else ref
    if not pointer.startswith("/"):
        raise UnresolvableRefError(f"Unsupported non-local or invalid $ref: {ref!r}")
    parts = pointer.split("/")[1:]
    tokens: list[str] = []
    for part in parts:
        decoded = unquote(part) if is_fragment else part
        tokens.append(unescape_token(decoded))
    return tokens


def format_pointer(tokens: list[str]) -> str:
    """Format reference tokens as an RFC 6901 JSON Pointer string."""
    if not tokens:
        return ""
    return "/" + "/".join(escape_token(t) for t in tokens)


def resolve_pointer(doc: dict[str, Any], ref: str) -> Any:
    """Resolve a local JSON Pointer against an OpenAPI document."""
    tokens = parse_pointer(ref)
    cur: Any = doc
    for token in tokens:
        if isinstance(cur, dict):
            if token not in cur:
                raise UnresolvableRefError(f"Missing key {token!r} while resolving {ref!r}")
            cur = cur[token]
        elif isinstance(cur, list):
            if not _ARRAY_INDEX_RE.match(token):
                raise UnresolvableRefError(f"Invalid RFC 6901 array index {token!r} in {ref!r}")
            idx = int(token)
            if idx < 0 or idx >= len(cur):
                raise UnresolvableRefError(f"List index {idx} out of range in {ref!r}")
            cur = cur[idx]
        else:
            raise UnresolvableRefError(f"Cannot traverse into scalar at {token!r} in {ref!r}")
    return cur
PY

cat > "${PKG}/resolver.py" <<'PY'
"""JSON Schema 2020-12 transitive $ref resolution, sibling merging, and allOf composition."""

from __future__ import annotations

from typing import Any

from .loader import InvalidSpecError
from .pointer import resolve_pointer

_UPPER_CONSTRAINTS = ("maximum", "exclusiveMaximum", "maxLength", "maxItems")
_LOWER_CONSTRAINTS = ("minimum", "exclusiveMinimum", "minLength", "minItems")


def _merge_types(base_type: Any, over_type: Any) -> Any:
    if base_type is None:
        return over_type
    if over_type is None:
        return base_type
    base_list = [base_type] if isinstance(base_type, str) else list(base_type)
    over_list = [over_type] if isinstance(over_type, str) else list(over_type)
    # If overlay adds nullability alongside base type, preserve union; otherwise prefer intersection or overlay.
    if set(over_list) == {"null"}:
        merged = sorted(set(base_list) | {"null"})
        return merged
    common = [t for t in base_list if t in over_list]
    if common:
        return common[0] if len(common) == 1 else sorted(set(common))
    return over_type


def merge_schema_dicts(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Combine two schema dicts (for 2020-12 $ref siblings and allOf branches)."""
    merged = dict(base)
    for key, val in overlay.items():
        if key == "$ref":
            continue
        if key == "properties" and isinstance(val, dict):
            base_props = dict(merged.get("properties") or {}) if isinstance(merged.get("properties"), dict) else {}
            for pname, pschema in val.items():
                if pname in base_props and isinstance(base_props[pname], dict) and isinstance(pschema, dict):
                    if "$ref" in base_props[pname] or "$ref" in pschema:
                        base_props[pname] = dict(pschema)
                    else:
                        base_props[pname] = merge_schema_dicts(base_props[pname], pschema)
                else:
                    base_props[pname] = pschema
            merged["properties"] = base_props
        elif key == "required" and isinstance(val, list):
            base_req = set(merged.get("required") or []) if isinstance(merged.get("required"), list) else set()
            merged["required"] = sorted(base_req | set(val))
        elif key == "additionalProperties":
            if "additionalProperties" not in merged:
                merged["additionalProperties"] = val
            else:
                cur_ap = merged["additionalProperties"]
                if cur_ap is False or val is False:
                    merged["additionalProperties"] = False
                elif isinstance(cur_ap, dict) and isinstance(val, dict):
                    merged["additionalProperties"] = merge_schema_dicts(cur_ap, val)
                elif isinstance(val, dict):
                    merged["additionalProperties"] = val
                elif isinstance(cur_ap, dict):
                    merged["additionalProperties"] = cur_ap
                else:
                    merged["additionalProperties"] = bool(cur_ap and val)
        elif key in _UPPER_CONSTRAINTS and isinstance(val, (int, float)) and not isinstance(val, bool):
            cur = merged.get(key)
            if isinstance(cur, (int, float)) and not isinstance(cur, bool):
                merged[key] = min(cur, val)
            else:
                merged[key] = val
        elif key in _LOWER_CONSTRAINTS and isinstance(val, (int, float)) and not isinstance(val, bool):
            cur = merged.get(key)
            if isinstance(cur, (int, float)) and not isinstance(cur, bool):
                merged[key] = max(cur, val)
            else:
                merged[key] = val
        elif key == "type":
            merged["type"] = _merge_types(merged.get("type"), val)
        elif key == "allOf" and isinstance(val, list):
            cur_all = list(merged.get("allOf") or []) if isinstance(merged.get("allOf"), list) else []
            merged["allOf"] = cur_all + list(val)
        else:
            merged[key] = val
    return merged


def dereference_once(
    schema: Any,
    doc: dict[str, Any],
    _seen_refs: set[str] | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Transitively resolve $ref chains while preserving 2020-12 sibling keywords."""
    if not isinstance(schema, dict):
        return {}, None
    if "$ref" not in schema:
        return dict(schema), None

    seen = set(_seen_refs) if _seen_refs is not None else set()
    ref = schema["$ref"]
    if not isinstance(ref, str):
        raise InvalidSpecError(f"Invalid $ref value: {ref!r}")
    if ref in seen:
        raise InvalidSpecError(f"Direct cyclic $ref chain detected involving {ref!r}")
    seen.add(ref)

    siblings = {k: v for k, v in schema.items() if k != "$ref"}
    target = resolve_pointer(doc, ref)
    if not isinstance(target, dict):
        raise InvalidSpecError(f"$ref {ref!r} did not resolve to a JSON object schema")

    resolved_target, terminal_ref = dereference_once(target, doc, seen)
    canonical_ref = terminal_ref or ref
    if siblings:
        resolved_target = merge_schema_dicts(resolved_target, siblings)
    return resolved_target, canonical_ref


def merge_all_of(
    schema: dict[str, Any],
    doc: dict[str, Any],
    _seen_refs: set[str] | None = None,
) -> dict[str, Any]:
    """Recursively resolve and merge allOf branches into a single schema dict."""
    branches = schema.get("allOf")
    if not isinstance(branches, list) or not branches:
        return dict(schema)

    base = {k: v for k, v in schema.items() if k != "allOf"}
    acc: dict[str, Any] = {}
    for branch in branches:
        resolved_branch, _ = resolve_schema(branch, doc, _seen_refs)
        acc = merge_schema_dicts(acc, resolved_branch)
    return merge_schema_dicts(acc, base)


def resolve_schema(
    schema: Any,
    doc: dict[str, Any],
    _seen_refs: set[str] | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Resolve transitive $ref chains, 2020-12 siblings, and allOf composition."""
    resolved, ref = dereference_once(schema, doc, _seen_refs)
    if "allOf" in resolved:
        next_seen = set(_seen_refs) if _seen_refs is not None else set()
        if ref is not None:
            next_seen.add(ref)
        resolved = merge_all_of(resolved, doc, next_seen)
    return resolved, ref
PY

cat > "${PKG}/cycles.py" <<'PY'
"""Coinductive cycle detection for recursive OpenAPI schema graphs."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CycleTracker:
    """Tracks active (old_ref, new_ref, variance) pairs on the recursion stack."""

    max_depth: int = 64
    depth: int = 0
    active_pairs: frozenset[tuple[str, str, str]] = field(default_factory=frozenset)

    def should_stop(self, old_ref: str | None, new_ref: str | None, variance: str) -> bool:
        """Return True if comparing this pair is coinductively cyclic."""
        if old_ref is not None and new_ref is not None:
            if (old_ref, new_ref, variance) in self.active_pairs:
                return True
        return self.depth > self.max_depth

    def enter(self, old_ref: str | None, new_ref: str | None, variance: str) -> "CycleTracker":
        """Return a child tracker with the current ref pair pushed onto the active stack."""
        next_pairs = self.active_pairs
        if old_ref is not None and new_ref is not None:
            next_pairs = self.active_pairs | {(old_ref, new_ref, variance)}
        return CycleTracker(
            max_depth=self.max_depth,
            depth=self.depth + 1,
            active_pairs=next_pairs,
        )
PY

cat > "${PKG}/variance.py" <<'PY'
"""Contravariant (request) and covariant (response) schema compatibility rules."""

from __future__ import annotations

from enum import Enum
from typing import Any

from .pointer import escape_token
from .report import ChangeItem

_UPPER_BOUNDS = ("maximum", "exclusiveMaximum", "maxLength", "maxItems")
_LOWER_BOUNDS = ("minimum", "exclusiveMinimum", "minLength", "minItems")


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
    if not types and ("properties" in schema or "required" in schema or "additionalProperties" in schema):
        types.add("object")
    if not types and "items" in schema:
        types.add("array")
    return types


def _type_accepted_by(candidate: str, allowed: set[str]) -> bool:
    if candidate in allowed:
        return True
    if candidate == "integer" and "number" in allowed:
        return True
    return False


def check_type_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare JSON Schema types and nullability under request/response variance."""
    old_types = normalize_types(old_schema)
    new_types = normalize_types(new_schema)
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    if not old_types or not new_types:
        return breaking, non_breaking

    old_null = "null" in old_types
    new_null = "null" in new_types
    if old_null and not new_null:
        if variance == Variance.CONTRAVARIANT:
            breaking.append(
                ChangeItem(
                    code="REQUEST_NULLABILITY_REMOVED",
                    path=path,
                    location=variance.value,
                    severity="breaking",
                    detail="Request schema no longer accepts null",
                )
            )
        else:
            non_breaking.append(
                ChangeItem(
                    code="RESPONSE_NULLABILITY_REMOVED",
                    path=path,
                    location=variance.value,
                    severity="non_breaking",
                    detail="Response schema is no longer nullable",
                )
            )
    elif not old_null and new_null:
        if variance == Variance.COVARIANT:
            breaking.append(
                ChangeItem(
                    code="RESPONSE_NULLABILITY_ADDED",
                    path=path,
                    location=variance.value,
                    severity="breaking",
                    detail="Response schema became nullable",
                )
            )
        else:
            non_breaking.append(
                ChangeItem(
                    code="REQUEST_NULLABILITY_ADDED",
                    path=path,
                    location=variance.value,
                    severity="non_breaking",
                    detail="Request schema now accepts null",
                )
            )

    old_nn = old_types - {"null"}
    new_nn = new_types - {"null"}
    if old_nn and new_nn and old_nn != new_nn:
        if variance == Variance.CONTRAVARIANT:
            # Need every old type to be accepted by new_nn.
            if any(not _type_accepted_by(t, new_nn) for t in old_nn):
                breaking.append(
                    ChangeItem(
                        code="REQUEST_TYPE_NARROWED",
                        path=path,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Request type narrowed from {sorted(old_nn)} to {sorted(new_nn)}",
                    )
                )
            else:
                non_breaking.append(
                    ChangeItem(
                        code="REQUEST_TYPE_WIDENED",
                        path=path,
                        location=variance.value,
                        severity="non_breaking",
                        detail=f"Request type widened from {sorted(old_nn)} to {sorted(new_nn)}",
                    )
                )
        else:
            # Covariant: need every new type to be accepted by old_nn.
            if any(not _type_accepted_by(t, old_nn) for t in new_nn):
                breaking.append(
                    ChangeItem(
                        code="RESPONSE_TYPE_WIDENED",
                        path=path,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Response type widened from {sorted(old_nn)} to {sorted(new_nn)}",
                    )
                )
            else:
                non_breaking.append(
                    ChangeItem(
                        code="RESPONSE_TYPE_NARROWED",
                        path=path,
                        location=variance.value,
                        severity="non_breaking",
                        detail=f"Response type narrowed from {sorted(old_nn)} to {sorted(new_nn)}",
                    )
                )

    return breaking, non_breaking


def check_required_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare required property sets under variance."""
    old_req = set(old_schema.get("required", []) or [])
    new_req = set(new_schema.get("required", []) or [])
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    for prop in sorted(new_req - old_req):
        prop_path = f"{path}/properties/{escape_token(prop)}"
        if variance == Variance.CONTRAVARIANT:
            breaking.append(
                ChangeItem(
                    code="REQUEST_REQUIRED_PROPERTY_ADDED",
                    path=prop_path,
                    location=variance.value,
                    severity="breaking",
                    detail=f"Request property '{prop}' became required",
                )
            )
        else:
            non_breaking.append(
                ChangeItem(
                    code="RESPONSE_REQUIRED_PROPERTY_ADDED",
                    path=prop_path,
                    location=variance.value,
                    severity="non_breaking",
                    detail=f"Response property '{prop}' is now guaranteed required",
                )
            )

    for prop in sorted(old_req - new_req):
        prop_path = f"{path}/properties/{escape_token(prop)}"
        if variance == Variance.COVARIANT:
            breaking.append(
                ChangeItem(
                    code="RESPONSE_REQUIRED_PROPERTY_REMOVED",
                    path=prop_path,
                    location=variance.value,
                    severity="breaking",
                    detail=f"Required response property '{prop}' is no longer required",
                )
            )
        else:
            non_breaking.append(
                ChangeItem(
                    code="REQUEST_REQUIRED_PROPERTY_REMOVED",
                    path=prop_path,
                    location=variance.value,
                    severity="non_breaking",
                    detail=f"Request property '{prop}' is no longer required",
                )
            )

    return breaking, non_breaking


def check_enum_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare enum sets under variance."""
    old_enum = old_schema.get("enum")
    new_enum = new_schema.get("enum")
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []
    if not isinstance(old_enum, list) or not isinstance(new_enum, list):
        return breaking, non_breaking

    for val in old_enum:
        if val not in new_enum:
            if variance == Variance.CONTRAVARIANT:
                breaking.append(
                    ChangeItem(
                        code="REQUEST_ENUM_VALUE_REMOVED",
                        path=path,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Request enum value {val!r} removed",
                    )
                )
            else:
                non_breaking.append(
                    ChangeItem(
                        code="RESPONSE_ENUM_VALUE_REMOVED",
                        path=path,
                        location=variance.value,
                        severity="non_breaking",
                        detail=f"Response enum value {val!r} removed",
                    )
                )

    for val in new_enum:
        if val not in old_enum:
            if variance == Variance.COVARIANT:
                breaking.append(
                    ChangeItem(
                        code="RESPONSE_ENUM_VALUE_ADDED",
                        path=path,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Response enum value {val!r} added",
                    )
                )
            else:
                non_breaking.append(
                    ChangeItem(
                        code="REQUEST_ENUM_VALUE_ADDED",
                        path=path,
                        location=variance.value,
                        severity="non_breaking",
                        detail=f"Request enum value {val!r} added",
                    )
                )

    return breaking, non_breaking


def _record_constraint_change(
    breaking: list[ChangeItem],
    non_breaking: list[ChangeItem],
    path: str,
    variance: Variance,
    tightened: bool,
    detail: str,
) -> None:
    if variance == Variance.CONTRAVARIANT:
        if tightened:
            breaking.append(
                ChangeItem(
                    code="REQUEST_CONSTRAINT_TIGHTENED",
                    path=path,
                    location=variance.value,
                    severity="breaking",
                    detail=detail,
                )
            )
        else:
            non_breaking.append(
                ChangeItem(
                    code="REQUEST_CONSTRAINT_RELAXED",
                    path=path,
                    location=variance.value,
                    severity="non_breaking",
                    detail=detail,
                )
            )
    else:
        if tightened:
            non_breaking.append(
                ChangeItem(
                    code="RESPONSE_CONSTRAINT_TIGHTENED",
                    path=path,
                    location=variance.value,
                    severity="non_breaking",
                    detail=detail,
                )
            )
        else:
            breaking.append(
                ChangeItem(
                    code="RESPONSE_CONSTRAINT_WIDENED",
                    path=path,
                    location=variance.value,
                    severity="breaking",
                    detail=detail,
                )
            )


def check_constraint_compatibility(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    path: str,
    variance: Variance,
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare numeric, string, pattern, and array constraints under variance."""
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    for key in _UPPER_BOUNDS:
        old_val = old_schema.get(key)
        new_val = new_schema.get(key)
        if old_val == new_val:
            continue
        if old_val is None and isinstance(new_val, (int, float)):
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=True,
                detail=f"Constraint {key}={new_val} added",
            )
        elif isinstance(old_val, (int, float)) and new_val is None:
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=False,
                detail=f"Constraint {key}={old_val} removed",
            )
        elif isinstance(old_val, (int, float)) and isinstance(new_val, (int, float)):
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=(new_val < old_val),
                detail=f"Constraint {key} changed from {old_val} to {new_val}",
            )

    for key in _LOWER_BOUNDS:
        old_val = old_schema.get(key)
        new_val = new_schema.get(key)
        if old_val == new_val:
            continue
        if old_val is None and isinstance(new_val, (int, float)):
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=True,
                detail=f"Constraint {key}={new_val} added",
            )
        elif isinstance(old_val, (int, float)) and new_val is None:
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=False,
                detail=f"Constraint {key}={old_val} removed",
            )
        elif isinstance(old_val, (int, float)) and isinstance(new_val, (int, float)):
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=(new_val > old_val),
                detail=f"Constraint {key} changed from {old_val} to {new_val}",
            )

    old_pat = old_schema.get("pattern")
    new_pat = new_schema.get("pattern")
    if old_pat != new_pat:
        if old_pat is None and isinstance(new_pat, str):
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=True,
                detail=f"Pattern {new_pat!r} added",
            )
        elif isinstance(old_pat, str) and new_pat is None:
            _record_constraint_change(
                breaking, non_breaking, path, variance, tightened=False,
                detail=f"Pattern {old_pat!r} removed",
            )
        else:
            # Pattern changed: incompatible in both directions.
            if variance == Variance.CONTRAVARIANT:
                breaking.append(
                    ChangeItem(
                        code="REQUEST_CONSTRAINT_TIGHTENED",
                        path=path,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Request pattern changed from {old_pat!r} to {new_pat!r}",
                    )
                )
            else:
                breaking.append(
                    ChangeItem(
                        code="RESPONSE_CONSTRAINT_WIDENED",
                        path=path,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Response pattern changed from {old_pat!r} to {new_pat!r}",
                    )
                )

    return breaking, non_breaking
PY

cat > "${PKG}/unions.py" <<'PY'
"""Order-independent discriminated and undiscriminated oneOf/anyOf union comparison."""

from __future__ import annotations

import json
from typing import Any, Callable

from .cycles import CycleTracker
from .pointer import escape_token, parse_pointer
from .report import ChangeItem
from .resolver import resolve_schema
from .variance import Variance, normalize_types


def _ref_short_name(ref: str) -> str:
    tokens = parse_pointer(ref)
    return tokens[-1] if tokens else ref


def _structural_signature(resolved: dict[str, Any]) -> str:
    types = sorted(normalize_types(resolved))
    req = sorted(resolved.get("required") or []) if isinstance(resolved.get("required"), list) else []
    props = sorted((resolved.get("properties") or {}).keys()) if isinstance(resolved.get("properties"), dict) else []
    sig = {
        "types": types,
        "required": req,
        "props": props,
        "const": resolved.get("const"),
        "enum": resolved.get("enum"),
    }
    return json.dumps(sig, sort_keys=True)


def extract_union_variants(
    schema: dict[str, Any],
    keyword: str,
    doc: dict[str, Any],
) -> dict[str, Any]:
    """Build deterministic mapping of canonical variant key -> branch schema."""
    branches = schema.get(keyword)
    if not isinstance(branches, list):
        return {}

    disc = schema.get("discriminator")
    disc_prop = disc.get("propertyName") if isinstance(disc, dict) and isinstance(disc.get("propertyName"), str) else None
    mapping = disc.get("mapping") if isinstance(disc, dict) and isinstance(disc.get("mapping"), dict) else {}

    # Invert mapping: ref_target -> list of discriminator keys
    ref_to_keys: dict[str, list[str]] = {}
    for dkey, target in mapping.items():
        if isinstance(dkey, str) and isinstance(target, str):
            ref_to_keys.setdefault(target, []).append(dkey)

    variants: dict[str, Any] = {}
    matched_mapping_keys: set[str] = set()

    for branch in branches:
        if not isinstance(branch, dict):
            continue
        raw_ref = branch.get("$ref") if isinstance(branch.get("$ref"), str) else None
        resolved, canonical_ref = resolve_schema(branch, doc)

        assigned_keys: list[str] = []
        if disc_prop:
            # 1. Explicit discriminator.mapping match (raw or canonical ref)
            if raw_ref and raw_ref in ref_to_keys:
                assigned_keys.extend(ref_to_keys[raw_ref])
            elif canonical_ref and canonical_ref in ref_to_keys:
                assigned_keys.extend(ref_to_keys[canonical_ref])

            # 2. const or single-element enum on discriminator property
            if not assigned_keys:
                props = resolved.get("properties")
                if isinstance(props, dict) and isinstance(props.get(disc_prop), dict):
                    d_field, _ = resolve_schema(props[disc_prop], doc)
                    if "const" in d_field:
                        assigned_keys.append(str(d_field["const"]))
                    elif isinstance(d_field.get("enum"), list) and len(d_field["enum"]) == 1:
                        assigned_keys.append(str(d_field["enum"][0]))

            # 3. Implicit component schema name fallback
            if not assigned_keys and (raw_ref or canonical_ref):
                assigned_keys.append(_ref_short_name(raw_ref or canonical_ref or ""))
        else:
            if raw_ref or canonical_ref:
                assigned_keys.append(_ref_short_name(raw_ref or canonical_ref or ""))

        if not assigned_keys:
            assigned_keys.append(_structural_signature(resolved))

        for key in sorted(set(assigned_keys)):
            variants[key] = branch
            matched_mapping_keys.add(key)

    # Include any explicit discriminator.mapping entries pointing directly to refs
    if disc_prop and mapping:
        for dkey in sorted(mapping.keys()):
            if dkey not in matched_mapping_keys and isinstance(mapping[dkey], str):
                variants[dkey] = {"$ref": mapping[dkey]}

    return variants


def compare_unions(
    old_schema: dict[str, Any],
    new_schema: dict[str, Any],
    old_doc: dict[str, Any],
    new_doc: dict[str, Any],
    path: str,
    variance: Variance,
    tracker: CycleTracker,
    compare_fn: Callable[..., tuple[list[ChangeItem], list[ChangeItem]]],
) -> tuple[list[ChangeItem], list[ChangeItem]]:
    """Compare oneOf/anyOf union branches by discriminator/canonical identity under variance."""
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    old_disc = old_schema.get("discriminator")
    new_disc = new_schema.get("discriminator")
    old_prop = old_disc.get("propertyName") if isinstance(old_disc, dict) else None
    new_prop = new_disc.get("propertyName") if isinstance(new_disc, dict) else None
    if old_prop is not None and new_prop is not None and old_prop != new_prop:
        breaking.append(
            ChangeItem(
                code="DISCRIMINATOR_PROPERTY_CHANGED",
                path=f"{path}/discriminator/propertyName",
                location=variance.value,
                severity="breaking",
                detail=f"Discriminator propertyName changed from {old_prop!r} to {new_prop!r}",
            )
        )

    for keyword in ("oneOf", "anyOf"):
        if not isinstance(old_schema.get(keyword), list) or not isinstance(new_schema.get(keyword), list):
            continue

        old_variants = extract_union_variants(old_schema, keyword, old_doc)
        new_variants = extract_union_variants(new_schema, keyword, new_doc)

        old_keys = set(old_variants.keys())
        new_keys = set(new_variants.keys())

        for removed_key in sorted(old_keys - new_keys):
            vpath = f"{path}/{keyword}/{escape_token(removed_key)}"
            if variance == Variance.CONTRAVARIANT:
                breaking.append(
                    ChangeItem(
                        code="REQUEST_UNION_VARIANT_REMOVED",
                        path=vpath,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Request {keyword} variant {removed_key!r} was removed",
                    )
                )
            else:
                non_breaking.append(
                    ChangeItem(
                        code="RESPONSE_UNION_VARIANT_REMOVED",
                        path=vpath,
                        location=variance.value,
                        severity="non_breaking",
                        detail=f"Response {keyword} variant {removed_key!r} was removed",
                    )
                )

        for added_key in sorted(new_keys - old_keys):
            vpath = f"{path}/{keyword}/{escape_token(added_key)}"
            if variance == Variance.COVARIANT:
                breaking.append(
                    ChangeItem(
                        code="RESPONSE_UNION_VARIANT_ADDED",
                        path=vpath,
                        location=variance.value,
                        severity="breaking",
                        detail=f"Response {keyword} variant {added_key!r} was added",
                    )
                )
            else:
                non_breaking.append(
                    ChangeItem(
                        code="REQUEST_UNION_VARIANT_ADDED",
                        path=vpath,
                        location=variance.value,
                        severity="non_breaking",
                        detail=f"Request {keyword} variant {added_key!r} was added",
                    )
                )

        for shared_key in sorted(old_keys & new_keys):
            b, nb = compare_fn(
                old_variants[shared_key],
                new_variants[shared_key],
                old_doc,
                new_doc,
                f"{path}/{keyword}/{escape_token(shared_key)}",
                variance,
                tracker,
            )
            breaking.extend(b)
            non_breaking.extend(nb)

    return breaking, non_breaking
PY

cat > "${PKG}/additional_props.py" <<'PY'
"""Strict additionalProperties variance semantics and recursive strict-gate auditing."""

from __future__ import annotations

from typing import Any, Callable

from .cycles import CycleTracker
from .loader import iter_operations
from .pointer import escape_token, format_pointer, parse_pointer
from .report import ChangeItem
from .resolver import resolve_schema
from .variance import Variance, normalize_types


def effective_additional_properties(schema: dict[str, Any]) -> bool | dict[str, Any]:
    """Return effective additionalProperties value (JSON Schema default is True)."""
    if "additionalProperties" not in schema:
        return True
    val = schema["additionalProperties"]
    if isinstance(val, bool):
        return val
    if isinstance(val, dict):
        return val
    return True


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
    """Compare boolean and schema-valued additionalProperties under variance."""
    old_types = normalize_types(old_schema)
    new_types = normalize_types(new_schema)
    if "object" not in old_types or "object" not in new_types:
        return [], []

    old_ap = effective_additional_properties(old_schema)
    new_ap = effective_additional_properties(new_schema)
    ap_path = f"{path}/additionalProperties"
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    if old_ap == new_ap:
        return breaking, non_breaking

    if isinstance(old_ap, dict) and isinstance(new_ap, dict):
        return compare_fn(old_ap, new_ap, old_doc, new_doc, ap_path, variance, tracker)

    # Determine whether the transition restricted (narrowed) or widened allowed extra properties.
    # Ordering: False < dict (schema) < True
    def _rank(v: bool | dict[str, Any]) -> int:
        if v is False:
            return 0
        if isinstance(v, dict):
            return 1
        return 2

    restricted = _rank(new_ap) < _rank(old_ap)
    if variance == Variance.CONTRAVARIANT:
        if restricted:
            breaking.append(
                ChangeItem(
                    code="REQUEST_ADDITIONAL_PROPERTIES_RESTRICTED",
                    path=ap_path,
                    location=variance.value,
                    severity="breaking",
                    detail=f"Request additionalProperties restricted from {old_ap!r} to {new_ap!r}",
                )
            )
        else:
            non_breaking.append(
                ChangeItem(
                    code="REQUEST_ADDITIONAL_PROPERTIES_WIDENED",
                    path=ap_path,
                    location=variance.value,
                    severity="non_breaking",
                    detail=f"Request additionalProperties widened from {old_ap!r} to {new_ap!r}",
                )
            )
    else:
        if restricted:
            non_breaking.append(
                ChangeItem(
                    code="RESPONSE_ADDITIONAL_PROPERTIES_RESTRICTED",
                    path=ap_path,
                    location=variance.value,
                    severity="non_breaking",
                    detail=f"Response additionalProperties restricted from {old_ap!r} to {new_ap!r}",
                )
            )
        else:
            breaking.append(
                ChangeItem(
                    code="RESPONSE_ADDITIONAL_PROPERTIES_WIDENED",
                    path=ap_path,
                    location=variance.value,
                    severity="breaking",
                    detail=f"Response additionalProperties widened from {old_ap!r} to {new_ap!r}",
                )
            )

    return breaking, non_breaking


def check_strict_schemas(doc: dict[str, Any]) -> list[str]:
    """Recursively audit every object schema in doc for explicit additionalProperties: false."""
    violations: set[str] = set()
    visited_refs: set[str] = set()

    def _walk(raw_schema: Any, pointer: str) -> None:
        if not isinstance(raw_schema, dict):
            return

        has_ref = isinstance(raw_schema.get("$ref"), str)
        siblings = {k: v for k, v in raw_schema.items() if k != "$ref"}

        resolved, canonical_ref = resolve_schema(raw_schema, doc)

        if has_ref and not siblings and canonical_ref is not None:
            # Pure $ref without local sibling overrides: audit at canonical target pointer once.
            if canonical_ref in visited_refs:
                return
            visited_refs.add(canonical_ref)
            target_pointer = format_pointer(parse_pointer(canonical_ref))
            _audit_resolved(resolved, target_pointer)
            return

        if has_ref and canonical_ref is not None:
            # Also ensure target component is audited, and audit the local sibling-merged schema.
            if canonical_ref not in visited_refs:
                visited_refs.add(canonical_ref)
                target_only, _ = resolve_schema({"$ref": canonical_ref}, doc)
                _audit_resolved(target_only, format_pointer(parse_pointer(canonical_ref)))
            _audit_resolved(resolved, pointer)
            return

        _audit_resolved(resolved, pointer)

    def _audit_resolved(resolved: dict[str, Any], pointer: str) -> None:
        types = normalize_types(resolved)
        if "object" in types:
            if effective_additional_properties(resolved) is not False:
                violations.add(pointer)

        props = resolved.get("properties")
        if isinstance(props, dict):
            for pname in sorted(props.keys()):
                _walk(props[pname], f"{pointer}/properties/{escape_token(pname)}")

        if isinstance(resolved.get("items"), dict):
            _walk(resolved["items"], f"{pointer}/items")

        ap = resolved.get("additionalProperties")
        if isinstance(ap, dict):
            _walk(ap, f"{pointer}/additionalProperties")

        for kw in ("oneOf", "anyOf", "allOf"):
            branches = resolved.get(kw)
            if isinstance(branches, list):
                for idx, branch in enumerate(branches):
                    _walk(branch, f"{pointer}/{kw}/{idx}")

    # 1. Walk all components.schemas
    components = doc.get("components")
    if isinstance(components, dict):
        schemas = components.get("schemas")
        if isinstance(schemas, dict):
            for name in sorted(schemas.keys()):
                ref_key = f"#/components/schemas/{escape_token(name)}"
                ptr = format_pointer(["components", "schemas", name])
                if ref_key not in visited_refs:
                    visited_refs.add(ref_key)
                    resolved, _ = resolve_schema(schemas[name], doc)
                    _audit_resolved(resolved, ptr)

    # 2. Walk all path operations
    for (path_key, method), op in iter_operations(doc).items():
        op_base = f"/paths/{escape_token(path_key)}/{method}"
        params = op.get("parameters")
        if isinstance(params, list):
            for idx, param in enumerate(params):
                if isinstance(param, dict) and isinstance(param.get("schema"), dict):
                    _walk(param["schema"], f"{op_base}/parameters/{idx}/schema")

        rb = op.get("requestBody")
        if isinstance(rb, dict) and isinstance(rb.get("content"), dict):
            for ct in sorted(rb["content"].keys()):
                media = rb["content"][ct]
                if isinstance(media, dict) and isinstance(media.get("schema"), dict):
                    _walk(media["schema"], f"{op_base}/requestBody/content/{escape_token(ct)}/schema")

        resps = op.get("responses")
        if isinstance(resps, dict):
            for status in sorted(resps.keys()):
                resp = resps[status]
                if isinstance(resp, dict) and isinstance(resp.get("content"), dict):
                    for ct in sorted(resp["content"].keys()):
                        media = resp["content"][ct]
                        if isinstance(media, dict) and isinstance(media.get("schema"), dict):
                            _walk(
                                media["schema"],
                                f"{op_base}/responses/{escape_token(str(status))}/content/{escape_token(ct)}/schema",
                            )

    return sorted(violations)
PY

cat > "${PKG}/diff_engine.py" <<'PY'
"""Core OpenAPI 3.1 schema diff engine."""

from __future__ import annotations

from typing import Any

from .additional_props import (
    check_strict_schemas,
    compare_additional_properties,
    effective_additional_properties,
)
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
    """Recursively compare two JSON Schema nodes under variance with coinductive cycle detection."""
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
        new_ap = effective_additional_properties(new_schema)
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
            ppath = f"{path}/properties/{escape_token(prop_name)}"
            if variance == Variance.COVARIANT:
                if prop_name in (old_schema.get("required") or []):
                    # Avoid duplicate if already emitted by check_required_compatibility
                    if not any(c.code == "RESPONSE_REQUIRED_PROPERTY_REMOVED" and c.path == ppath for c in breaking):
                        breaking.append(
                            ChangeItem(
                                code="RESPONSE_REQUIRED_PROPERTY_REMOVED",
                                path=ppath,
                                location=variance.value,
                                severity="breaking",
                                detail=f"Required response property '{prop_name}' was removed",
                            )
                        )
                else:
                    non_breaking.append(
                        ChangeItem(
                            code="RESPONSE_OPTIONAL_PROPERTY_REMOVED",
                            path=ppath,
                            location=variance.value,
                            severity="non_breaking",
                            detail=f"Optional response property '{prop_name}' was removed",
                        )
                    )
            else:
                if new_ap is False:
                    breaking.append(
                        ChangeItem(
                            code="REQUEST_PROPERTY_REMOVED",
                            path=ppath,
                            location=variance.value,
                            severity="breaking",
                            detail=f"Request property '{prop_name}' was removed while additionalProperties is false",
                        )
                    )
                else:
                    non_breaking.append(
                        ChangeItem(
                            code="REQUEST_PROPERTY_REMOVED",
                            path=ppath,
                            location=variance.value,
                            severity="non_breaking",
                            detail=f"Request property '{prop_name}' was removed (still accepted via additionalProperties)",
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


def _index_parameters(op: dict[str, Any], doc: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    params = op.get("parameters")
    out: dict[tuple[str, str], dict[str, Any]] = {}
    if not isinstance(params, list):
        return out
    for raw in params:
        resolved, _ = resolve_schema(raw, doc)
        name = resolved.get("name")
        loc = resolved.get("in")
        if isinstance(name, str) and isinstance(loc, str):
            out[(loc, name)] = resolved
    return out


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

        # Parameters
        old_params = _index_parameters(old_op, old_doc)
        new_params = _index_parameters(new_op, new_doc)
        for pkey in sorted(set(old_params.keys()) - set(new_params.keys())):
            loc, pname = pkey
            breaking.append(
                ChangeItem(
                    code="REQUEST_PARAMETER_REMOVED",
                    path=f"{op_base}/parameters/{escape_token(loc)}:{escape_token(pname)}",
                    location="request",
                    severity="breaking",
                    detail=f"Request {loc} parameter '{pname}' was removed",
                )
            )
        for pkey in sorted(set(new_params.keys()) - set(old_params.keys())):
            loc, pname = pkey
            ppath = f"{op_base}/parameters/{escape_token(loc)}:{escape_token(pname)}"
            if new_params[pkey].get("required") is True:
                breaking.append(
                    ChangeItem(
                        code="REQUEST_REQUIRED_PARAMETER_ADDED",
                        path=ppath,
                        location="request",
                        severity="breaking",
                        detail=f"Required {loc} parameter '{pname}' was added",
                    )
                )
            else:
                non_breaking.append(
                    ChangeItem(
                        code="REQUEST_OPTIONAL_PARAMETER_ADDED",
                        path=ppath,
                        location="request",
                        severity="non_breaking",
                        detail=f"Optional {loc} parameter '{pname}' was added",
                    )
                )
        for pkey in sorted(set(old_params.keys()) & set(new_params.keys())):
            loc, pname = pkey
            ppath = f"{op_base}/parameters/{escape_token(loc)}:{escape_token(pname)}"
            oparam = old_params[pkey]
            nparam = new_params[pkey]
            if oparam.get("required") is not True and nparam.get("required") is True:
                breaking.append(
                    ChangeItem(
                        code="REQUEST_REQUIRED_PARAMETER_ADDED",
                        path=ppath,
                        location="request",
                        severity="breaking",
                        detail=f"Request {loc} parameter '{pname}' became required",
                    )
                )
            if isinstance(oparam.get("schema"), dict) and isinstance(nparam.get("schema"), dict):
                b, nb = compare_schemas(
                    oparam["schema"],
                    nparam["schema"],
                    old_doc,
                    new_doc,
                    f"{ppath}/schema",
                    Variance.CONTRAVARIANT,
                )
                breaking.extend(b)
                non_breaking.extend(nb)

        # Request Body
        old_rb_raw = old_op.get("requestBody")
        new_rb_raw = new_op.get("requestBody")
        if isinstance(old_rb_raw, dict) and isinstance(new_rb_raw, dict):
            old_rb, _ = resolve_schema(old_rb_raw, old_doc)
            new_rb, _ = resolve_schema(new_rb_raw, new_doc)
            if old_rb.get("required") is not True and new_rb.get("required") is True:
                breaking.append(
                    ChangeItem(
                        code="REQUEST_BODY_NOW_REQUIRED",
                        path=f"{op_base}/requestBody",
                        location="request",
                        severity="breaking",
                        detail="Request body changed from optional to required",
                    )
                )
            old_content = old_rb.get("content", {})
            new_content = new_rb.get("content", {})
            for ct in sorted(set(old_content.keys()) - set(new_content.keys())):
                breaking.append(
                    ChangeItem(
                        code="REQUEST_CONTENT_TYPE_REMOVED",
                        path=f"{op_base}/requestBody/content/{escape_token(ct)}",
                        location="request",
                        severity="breaking",
                        detail=f"Request content-type '{ct}' was removed",
                    )
                )
            for ct in sorted(set(old_content.keys()) & set(new_content.keys())):
                old_s = (old_content[ct] or {}).get("schema")
                new_s = (new_content[ct] or {}).get("schema")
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

        # Responses
        old_resps = old_op.get("responses", {})
        new_resps = new_op.get("responses", {})
        if isinstance(old_resps, dict) and isinstance(new_resps, dict):
            for status in sorted(set(old_resps.keys()) - set(new_resps.keys())):
                breaking.append(
                    ChangeItem(
                        code="RESPONSE_STATUS_REMOVED",
                        path=f"{op_base}/responses/{escape_token(str(status))}",
                        location="response",
                        severity="breaking",
                        detail=f"Response status '{status}' was removed",
                    )
                )
            for status in sorted(set(old_resps.keys()) & set(new_resps.keys())):
                old_r, _ = resolve_schema(old_resps[status] or {}, old_doc)
                new_r, _ = resolve_schema(new_resps[status] or {}, new_doc)
                old_content = old_r.get("content", {})
                new_content = new_r.get("content", {})
                for ct in sorted(set(old_content.keys()) - set(new_content.keys())):
                    breaking.append(
                        ChangeItem(
                            code="RESPONSE_CONTENT_TYPE_REMOVED",
                            path=f"{op_base}/responses/{escape_token(str(status))}/content/{escape_token(ct)}",
                            location="response",
                            severity="breaking",
                            detail=f"Response content-type '{ct}' for status '{status}' was removed",
                        )
                    )
                for ct in sorted(set(old_content.keys()) & set(new_content.keys())):
                    old_s = (old_content[ct] or {}).get("schema")
                    new_s = (new_content[ct] or {}).get("schema")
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
PY

cat > "${PKG}/migrator.py" <<'PY'
"""Deterministic expand/harden/contract migration plan generator."""

from __future__ import annotations

from .report import ChangeItem, MigrationStep


def _remediation_for(change: ChangeItem) -> str:
    code = change.code
    if code == "STRICT_ADDITIONAL_PROPERTIES_VIOLATION":
        return "Add explicit additionalProperties: false to the object schema before rollout."
    if code.startswith("REQUEST_"):
        return "Introduce a versioned endpoint or accept both old and new request shapes during a deprecation window."
    if code.startswith("RESPONSE_"):
        return "Keep the previous response contract active behind a version header or new route until clients upgrade."
    if code == "DISCRIMINATOR_PROPERTY_CHANGED":
        return "Dual-emit the legacy and new discriminator properties before switching clients."
    if code == "OPERATION_REMOVED":
        return "Deprecate the operation with Sunset headers and migrate active callers before removal."
    return "Coordinate a versioned rollout and verify client compatibility before applying this breaking change."


def plan_migration(
    breaking_changes: list[ChangeItem],
    non_breaking_changes: list[ChangeItem],
    strict_violations: list[str] | None = None,
) -> list[MigrationStep]:
    """Emit deterministic phased migration steps (expand -> harden -> contract)."""
    steps: list[MigrationStep] = []
    order = 1

    # Phase 1: expand (safe non-breaking changes)
    sorted_safe = sorted(
        non_breaking_changes,
        key=lambda c: (c.path, c.code, c.location, c.detail),
    )
    for change in sorted_safe:
        steps.append(
            MigrationStep(
                step_id=f"step-{order:03d}",
                order=order,
                phase="expand",
                action=change.code.lower(),
                path=change.path,
                location=change.location,
                risk="safe",
                summary=change.detail,
                remediation="Safe backwards-compatible change; deploy directly.",
            )
        )
        order += 1

    # Phase 2: harden (strict additionalProperties violations)
    strict_paths = sorted(set(strict_violations or []))
    for vpath in strict_paths:
        steps.append(
            MigrationStep(
                step_id=f"step-{order:03d}",
                order=order,
                phase="harden",
                action="enforce_strict_additional_properties",
                path=vpath,
                location="schema",
                risk="breaking",
                summary=f"Object schema at {vpath} omits explicit additionalProperties: false",
                remediation="Add explicit additionalProperties: false to the object schema before rollout.",
            )
        )
        order += 1

    # Phase 3: contract (breaking changes excluding strict gate items already in harden)
    sorted_breaking = sorted(
        [c for c in breaking_changes if c.code != "STRICT_ADDITIONAL_PROPERTIES_VIOLATION"],
        key=lambda c: (c.path, c.code, c.location, c.detail),
    )
    for change in sorted_breaking:
        steps.append(
            MigrationStep(
                step_id=f"step-{order:03d}",
                order=order,
                phase="contract",
                action=change.code.lower(),
                path=change.path,
                location=change.location,
                risk="breaking",
                summary=change.detail,
                remediation=_remediation_for(change),
            )
        )
        order += 1

    return steps
PY

echo "Oracle solution applied to ${PKG}."

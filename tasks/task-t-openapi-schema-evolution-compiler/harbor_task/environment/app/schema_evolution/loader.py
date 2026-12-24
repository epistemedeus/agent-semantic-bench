"""OpenAPI 3.1 document loading and basic structural validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SchemaEvolutionError(Exception):
    """Base error for schema evolution failures."""


class InvalidSpecError(SchemaEvolutionError):
    """Raised when an OpenAPI document is malformed or unsupported."""


HTTP_METHODS = ("get", "post", "put", "patch", "delete", "options", "head")


def load_spec(path: str | Path) -> dict[str, Any]:
    """Load and validate an OpenAPI 3.1 JSON document from disk."""
    p = Path(path)
    if not p.is_file():
        raise InvalidSpecError(f"Spec file not found: {p}")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InvalidSpecError(f"Failed to parse JSON spec {p}: {exc}") from exc
    return validate_spec(raw)


def validate_spec(doc: Any) -> dict[str, Any]:
    """Validate minimal OpenAPI 3.x document structure."""
    if not isinstance(doc, dict):
        raise InvalidSpecError("OpenAPI document must be a JSON object")
    version = doc.get("openapi")
    if not isinstance(version, str) or not version.startswith("3."):
        raise InvalidSpecError(f"Unsupported or missing openapi version: {version!r}")
    paths = doc.get("paths")
    if not isinstance(paths, dict):
        raise InvalidSpecError("OpenAPI document must include a 'paths' object")
    components = doc.get("components")
    if components is not None and not isinstance(components, dict):
        raise InvalidSpecError("'components' must be an object when present")
    return doc


def iter_operations(doc: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """Return mapping of (path_template, method) -> operation object."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    paths = doc.get("paths", {})
    for path_key in sorted(paths.keys()):
        path_item = paths[path_key]
        if not isinstance(path_item, dict):
            continue
        for method in HTTP_METHODS:
            op = path_item.get(method)
            if isinstance(op, dict):
                out[(path_key, method)] = op
    return out

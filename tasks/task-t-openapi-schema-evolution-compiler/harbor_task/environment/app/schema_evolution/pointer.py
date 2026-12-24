"""RFC 6901 JSON Pointer parsing and lookup."""

from __future__ import annotations

from typing import Any

from .loader import SchemaEvolutionError


class UnresolvableRefError(SchemaEvolutionError):
    """Raised when a local JSON Pointer $ref cannot be resolved."""


def escape_token(token: str) -> str:
    """Escape a JSON Pointer token per RFC 6901."""
    return token.replace("~", "~0").replace("/", "~1")


def unescape_token(token: str) -> str:
    """Unescape a JSON Pointer token."""
    # Buggy starter: unescapes ~0 before ~1 (corrupting ~01 -> /) and omits percent-decoding.
    return token.replace("~0", "~").replace("~1", "/")


def parse_pointer(ref: str) -> list[str]:
    """Parse a local JSON Pointer or URI fragment pointer into reference tokens."""
    if not isinstance(ref, str):
        raise UnresolvableRefError(f"Non-string $ref: {ref!r}")
    if ref == "" or ref == "#":
        return []
    pointer = ref[1:] if ref.startswith("#") else ref
    if not pointer.startswith("/"):
        raise UnresolvableRefError(f"Unsupported non-local or invalid $ref: {ref!r}")
    return [unescape_token(part) for part in pointer.split("/")[1:]]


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
            try:
                idx = int(token)
            except ValueError as exc:
                raise UnresolvableRefError(f"Invalid list index {token!r} in {ref!r}") from exc
            if idx < 0 or idx >= len(cur):
                raise UnresolvableRefError(f"List index {idx} out of range in {ref!r}")
            cur = cur[idx]
        else:
            raise UnresolvableRefError(f"Cannot traverse into scalar at {token!r} in {ref!r}")
    return cur

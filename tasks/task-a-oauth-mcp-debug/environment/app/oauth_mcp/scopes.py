"""OAuth 2.1 scope parsing and validation utilities."""

from __future__ import annotations

import unicodedata

SUPPORTED_SCOPES = ("mcp:read", "mcp:write", "mcp:admin")
FORBIDDEN_DCR_SCOPES = frozenset({"mcp:admin", "mcp:superadmin"})


def _strip_invisible(token: str) -> str:
    return "".join(ch for ch in token if unicodedata.category(ch) != "Cf")


def parse_scopes(raw_scope: str) -> list[str]:
    """Parse a space-delimited scope string into scope tokens."""
    if not isinstance(raw_scope, str):
        raise ValueError("scope must be a string")
    tokens = [tok for tok in raw_scope.split() if tok]
    if not tokens:
        raise ValueError("scope must not be empty")
    return tokens


def validate_scope_string(raw_scope: str, allowed: tuple[str, ...] = SUPPORTED_SCOPES) -> list[str]:
    """Validate requested scopes against allowed scopes."""
    tokens = parse_scopes(raw_scope)
    allowed_set = set(allowed)
    for tok in tokens:
        cleaned = _strip_invisible(tok)
        if cleaned not in allowed_set:
            raise ValueError(f"unsupported scope: {tok!r}")
    return tokens


def validate_dcr_scopes(raw_scope: str) -> list[str]:
    """Validate scopes requested during Dynamic Client Registration."""
    tokens = parse_scopes(raw_scope)
    for tok in tokens:
        if tok in FORBIDDEN_DCR_SCOPES:
            raise ValueError(f"forbidden registration scope: {tok!r}")
        cleaned = _strip_invisible(tok)
        if cleaned not in SUPPORTED_SCOPES:
            raise ValueError(f"unsupported scope: {tok!r}")
    return tokens


def has_scope(granted_scopes: list[str], required: str) -> bool:
    """Return True if the granted scope list includes required."""
    normalized = {_strip_invisible(s) for s in granted_scopes}
    return required in normalized

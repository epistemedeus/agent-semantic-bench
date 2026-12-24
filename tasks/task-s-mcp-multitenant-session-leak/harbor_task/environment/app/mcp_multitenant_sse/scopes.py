"""OAuth 2.1 scope parsing and validation."""

from __future__ import annotations


class InvalidScopeError(ValueError):
    """Raised when a bearer token carries malformed scope syntax."""


def parse_scopes(scope_claim: str | None) -> tuple[str, ...]:
    """Parse the OAuth scope claim into a tuple of scope tokens.

    NOTE: Starter implementation performs loose splitting without rejecting
    zero-width Unicode characters, control characters, or non-ASCII tokens.
    """
    if not scope_claim:
        return ()
    if not isinstance(scope_claim, str):
        return ()
    tokens = [tok for tok in scope_claim.split(" ") if tok]
    return tuple(tokens)


def has_scope(granted_scopes: tuple[str, ...], required_scope: str) -> bool:
    """Check whether granted_scopes authorizes required_scope.

    NOTE: Starter implementation uses loose substring matching.
    """
    joined = " ".join(granted_scopes)
    return required_scope in joined

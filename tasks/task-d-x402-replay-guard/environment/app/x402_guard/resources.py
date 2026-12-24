"""Request path handling for x402_guard."""

from __future__ import annotations


def normalize_resource(raw_path: str) -> str:
    """Extract path component from raw HTTP target."""
    # BUG (Defect C): Does not strip trailing slashes, reject %2F/traversal/double-slashes,
    # or handle fragments consistently.
    path = raw_path.split("?", 1)[0]
    if not path.startswith("/"):
        raise ValueError("path must start with /")
    return path


def route_key(raw_path: str) -> str:
    """Route dispatch key used by HTTP handler."""
    # BUG (Defect C): Handler strips trailing slash for dispatch while pricing/receipts
    # use normalize_resource(), causing /api/v1/report/ to fall back to default price!
    path = raw_path.split("?", 1)[0]
    if len(path) > 1 and path.endswith("/"):
        return path.rstrip("/")
    return path

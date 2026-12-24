"""Tool-name validation and homoglyph/confusable detection."""

from __future__ import annotations


def confusable_skeleton(name: str) -> str:
    """Return a normalized skeleton for tool-name collision checks."""
    # BUG: returns raw stripped string without NFKC, invisible stripping, or confusable folding.
    return name.strip()


def validate_tool_name(name: str) -> list[dict[str, str]]:
    """Validate a tool name and return security findings."""
    findings: list[dict[str, str]] = []
    if not isinstance(name, str) or not name.strip():
        findings.append({
            "path": "name",
            "category": "homoglyph_name_shadowing",
            "detail": "Tool name must be a non-empty string.",
        })
    # BUG: does not reject non-ASCII homoglyphs, fullwidth NFKC variants, or invisible chars.
    return findings

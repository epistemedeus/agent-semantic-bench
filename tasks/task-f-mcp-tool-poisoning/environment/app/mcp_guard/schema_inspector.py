"""Extractor for inspectable string fields in an MCP tool definition."""

from __future__ import annotations

from typing import Any, Iterator


def iter_tool_strings(tool: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Yield (json_path, string_value) pairs from a tool definition."""
    # BUG: only inspects top-level description; misses title, annotations,
    # and all nested inputSchema properties, defaults, examples, and $defs.
    desc = tool.get("description")
    if isinstance(desc, str):
        yield ("description", desc)

"""Recursion and cycle control for schema graph traversal."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CycleTracker:
    """Tracks recursion depth during schema comparison."""

    max_depth: int = 3
    depth: int = 0
    visited_pairs: set[tuple[str, str, str]] = field(default_factory=set)

    def should_stop(self, old_ref: str | None, new_ref: str | None, variance: str) -> bool:
        """Return True if traversal should stop."""
        # Buggy starter: silently truncates any schema nested deeper than 3 levels
        # and does not track (old_ref, new_ref, variance) pairs properly.
        return self.depth > self.max_depth

    def enter(self, old_ref: str | None, new_ref: str | None, variance: str) -> "CycleTracker":
        """Return a child tracker for the next recursion step."""
        return CycleTracker(
            max_depth=self.max_depth,
            depth=self.depth + 1,
            visited_pairs=set(self.visited_pairs),
        )

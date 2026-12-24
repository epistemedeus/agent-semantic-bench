"""Discriminated and undiscriminated oneOf/anyOf union comparison."""

from __future__ import annotations

from typing import Any, Callable

from .cycles import CycleTracker
from .report import ChangeItem
from .variance import Variance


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
    """Compare oneOf/anyOf union branches."""
    breaking: list[ChangeItem] = []
    non_breaking: list[ChangeItem] = []

    for keyword in ("oneOf", "anyOf"):
        old_branches = old_schema.get(keyword)
        new_branches = new_schema.get(keyword)
        if not isinstance(old_branches, list) or not isinstance(new_branches, list):
            continue

        # Buggy starter: compares strictly by list index, ignoring discriminator.mapping
        # and treating any length change as breaking regardless of variance.
        if len(old_branches) != len(new_branches):
            breaking.append(
                ChangeItem(
                    code="UNION_VARIANT_COUNT_CHANGED",
                    path=f"{path}/{keyword}",
                    location=variance.value,
                    severity="breaking",
                    detail=f"{keyword} count changed from {len(old_branches)} to {len(new_branches)}",
                )
            )
        for idx, (ob, nb) in enumerate(zip(old_branches, new_branches)):
            b, nb_items = compare_fn(
                ob,
                nb,
                old_doc,
                new_doc,
                f"{path}/{keyword}/{idx}",
                variance,
                tracker.enter(None, None, variance.value),
            )
            breaking.extend(b)
            non_breaking.extend(nb_items)

    return breaking, non_breaking

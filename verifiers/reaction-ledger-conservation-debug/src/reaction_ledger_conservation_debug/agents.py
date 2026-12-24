"""Reference agents for verifying reward separation (noop=0.0, naive=0.0, oracle=1.0)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .fixtures import NAIVE_PATCHES, ORACLE_PATCHES, apply_patches

AgentFn = Callable[[Path], None]


def noop_agent(workspace_dir: Path) -> None:
    """Leaves the buggy workspace untouched."""
    _ = workspace_dir


def naive_patch_agent(workspace_dir: Path) -> None:
    """Fixes only SI unit conversion constants while leaving the other 4 defects intact."""
    apply_patches(workspace_dir, NAIVE_PATCHES)


def oracle_agent(workspace_dir: Path) -> None:
    """Applies the complete 5-root-cause scientific and numerical fix."""
    apply_patches(workspace_dir, ORACLE_PATCHES)

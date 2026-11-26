"""Filesystem guards shared by the API and the scheduled mirror process."""

from pathlib import Path


def require_disjoint_paths(*paths: str | Path) -> None:
    """Reject aliases, symlinks, and ancestor/descendant pairs before any write."""
    resolved = [Path(p).resolve() for p in paths]
    for i, first in enumerate(resolved):
        for second in resolved[i + 1:]:
            if first.is_relative_to(second) or second.is_relative_to(first):
                raise ValueError(f"Storage paths must not overlap: {first} and {second}")

"""Pure cardinality check. Venue adapters own account-id and alias semantics."""
from collections.abc import Callable, Iterable
from typing import TypeVar

_T = TypeVar("_T")


def unique_row(rows: Iterable[_T], matches: Callable[[_T], bool], error: str) -> _T:
    """Return the sole matching input row, never a first-row fallback."""
    selected = (row for row in rows if matches(row))
    try:
        first = next(selected)
    except StopIteration:
        raise RuntimeError(error) from None
    for _ in selected:
        raise RuntimeError(error)
    return first

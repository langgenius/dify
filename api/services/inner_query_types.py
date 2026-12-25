"""Shared framework-neutral pagination and sorting types for inner query services."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True, slots=True)
class PageResult[T]:
    """Generic offset-paginated query result.

    ``total`` is ``None`` when the caller opted out of counting via ``include_count=False``.
    """

    items: tuple[T, ...]
    total: int | None
    offset: int
    limit: int


def dedupe_ids(values: Sequence[str]) -> tuple[str, ...]:
    """Return unique string identifiers preserving first-seen order.

    Preconditions:
        ``values`` is a sequence of string identifiers.
    Postconditions:
        Returns a tuple with no duplicates in first-seen order.
    """
    return tuple(dict.fromkeys(values))

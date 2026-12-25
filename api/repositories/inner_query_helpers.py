"""Shared SQLAlchemy expression helpers for domain inner query repositories."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy import ColumnElement, and_, func, or_

from services.inner_query_types import SortOrder

_IN_CHUNK_SIZE = 500


def _chunks(values: Sequence[str], size: int = _IN_CHUNK_SIZE) -> tuple[tuple[str, ...], ...]:
    """Split ``values`` into non-empty slices of at most ``size`` items.

    Preconditions:
        ``size >= 1``.
    Postconditions:
        Returns slices covering every element of ``values`` in order.
    """
    return tuple(tuple(values[idx : idx + size]) for idx in range(0, len(values), size))


def chunked_in(column: Any, values: Sequence[str]) -> ColumnElement[bool]:
    """Build a portable chunked ``IN`` predicate.

    Preconditions:
        ``column`` is a SQLAlchemy column expression.
    Postconditions:
        Returns ``sa.false()`` for empty ``values``; otherwise an OR of chunked ``IN`` clauses.
    """
    if not values:
        return sa.false()
    parts = [column.in_(chunk) for chunk in _chunks(values)]
    return parts[0] if len(parts) == 1 else or_(*parts)


def chunked_not_in(column: Any, values: Sequence[str]) -> ColumnElement[bool]:
    """Build a portable chunked ``NOT IN`` predicate.

    Preconditions:
        ``column`` is a SQLAlchemy column expression.
    Postconditions:
        Returns ``sa.true()`` for empty ``values``; otherwise an AND of chunked ``NOT IN`` clauses.
    """
    if not values:
        return sa.true()
    parts = [column.notin_(chunk) for chunk in _chunks(values)]
    return parts[0] if len(parts) == 1 else and_(*parts)


def icontains(column: Any, substring: str) -> ColumnElement[bool]:
    """Build a case-insensitive substring predicate with escaped LIKE wildcards.

    Preconditions:
        ``column`` is a text SQLAlchemy column and ``substring`` is a string.
    Postconditions:
        Returns a SQLAlchemy LIKE predicate escaping ``\\``, ``%``, and ``_``.
    """
    escaped = substring.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return func.lower(column).like(f"%{escaped.lower()}%", escape="\\")


def order_by(primary: Any, tiebreaker: Any, order: SortOrder) -> tuple[Any, Any]:
    """Return deterministic primary and tie-breaker SQLAlchemy order expressions.

    Preconditions:
        ``primary`` and ``tiebreaker`` are SQLAlchemy column expressions.
    Postconditions:
        Returns a 2-tuple ordered by ``order`` with an ascending tie-breaker.
    """
    if order == SortOrder.ASC:
        return (primary.asc(), tiebreaker.asc())
    return (primary.desc(), tiebreaker.asc())

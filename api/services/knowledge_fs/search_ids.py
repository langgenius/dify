"""Bound the exact SQL-authorized ID set before any native search or client setup."""

import base64
from collections.abc import Iterator
from itertools import batched
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BeforeValidator, Field, ValidationInfo

from services.knowledge_fs.search_deadline import SearchDeadline

Identifier = Annotated[
    str,
    Field(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"),
    AfterValidator(str.lower),
]
NATIVE_WINDOW = 2048
_MAX_POINTS = 4 * NATIVE_WINDOW
_MAX_CHARS = 4 * ((_MAX_POINTS * 16 + 2) // 3)
_LegacyIds = Annotated[list[Identifier], Field(max_length=NATIVE_WINDOW)]
_PackedIds = Annotated[
    str,
    Field(
        max_length=_MAX_CHARS,
        description="Search only. Canonical Base64 of consecutive 16-byte UUIDs in network order.",
    ),
]


def _decode_ids(value: object, info: ValidationInfo) -> object:
    """Accept one legacy list or 2–4 packed search windows. Never truncate or broaden a filter.

    The operation must be validated before ids. The owning request validates uniqueness
    over the entire decoded list. Invalid encoding and invalid bounds fail before I/O.
    """
    if not isinstance(value, str):
        if not isinstance(value, (list, tuple)) or len(value) > NATIVE_WINDOW:
            raise ValueError("Invalid point ID list")
        return value
    if info.data.get("operation") != "search" or len(value) > _MAX_CHARS:
        raise ValueError("Invalid packed search")
    raw = base64.b64decode(value, validate=True)
    count, remainder = divmod(len(raw), 16)
    if remainder or not NATIVE_WINDOW < count <= _MAX_POINTS or base64.b64encode(raw).decode("ascii") != value:
        raise ValueError("Invalid packed search IDs")
    return [str(UUID(bytes=raw[offset : offset + 16])) for offset in range(0, len(raw), 16)]


AuthorizedIds = Annotated[
    list[Identifier],
    BeforeValidator(_decode_ids, json_schema_input_type=_LegacyIds | _PackedIds),
]


def search_windows(ids: list[str], deadline: SearchDeadline | None) -> Iterator[list[str]]:
    """Yield the original filters in order. A blocking SDK may exhaust the budget without yielding."""
    for window in batched(ids, NATIVE_WINDOW, strict=False):
        if deadline is not None:
            deadline.remaining()
        yield list(window)

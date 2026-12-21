"""Values, port and errors of one-shot calls."""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum
from typing import Any, Final, Protocol

from pydantic import BaseModel, ConfigDict

# The record holds the caller's login, so this is also the longest that login is kept.
CALL_LIFE: Final = timedelta(minutes=5)
MAX_KEPT_ANSWER_BYTES: Final = 1024 * 1024
BUSY_RETRY_AFTER: Final = timedelta(seconds=5)


class CallState(StrEnum):
    UNUSED = "unused"
    RUNNING = "running"
    FINISHED = "finished"


class _Value(BaseModel):
    model_config = ConfigDict(frozen=True)


class CallPart(_Value):
    """One file the command sends. ``name`` is the server's own, so no text of the caller names a form part."""

    name: str
    field: str
    file_name: str
    mime_type: str
    folder: bool
    sha256: str | None


class KeptAnswer(_Value):
    """What the operation answered. ``body`` is None when the answer was not JSON."""

    status: int
    body: Any


class PlannedCall(_Value):
    """One operation, ready to run once its files arrive. ``input`` holds a part's name where its file goes."""

    op: str
    input: dict[str, Any]
    catalog: str
    authorization: str | None
    trace_id: str | None
    changes: bool
    parts: tuple[CallPart, ...]


class CallRecord(_Value):
    call: PlannedCall
    state: CallState = CallState.UNUSED
    answer: KeptAnswer | None = None


class IssuedCall(_Value):
    """``secret`` is shown once; nothing the server stores holds it."""

    id: str
    secret: str


class OpenedCall(_Value):
    """A record and the stored bytes it was read from, which the next change of state must still find."""

    id: str
    secret: str
    sealed: bytes
    record: CallRecord


class OneShotCallStore(Protocol):
    """Sealed records by id. Every change is one atomic step, and none of them extends a record's life."""

    def create(self, call_id: str, sealed: bytes, *, life: timedelta) -> None: ...
    def get(self, call_id: str) -> bytes | None: ...

    def replace(self, call_id: str, *, expected: bytes, sealed: bytes) -> bool:
        """Postcondition: True when the live record was exactly ``expected`` and is now ``sealed``, with its end time
        unchanged. False with nothing written otherwise, also when the record has expired."""
        ...

    def remove(self, call_id: str, *, expected: bytes) -> bool:
        """Postcondition: True when the live record was exactly ``expected`` and is now gone."""
        ...


class CallGoneError(Exception):
    """Unknown, expired, already used, or a wrong secret. These are not told apart, on purpose."""


class CallTakenError(Exception):
    """Another use of the same call claimed it first."""

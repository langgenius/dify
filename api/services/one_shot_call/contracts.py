"""Values, port and errors of one-shot calls."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final, Protocol

from pydantic import BaseModel, ConfigDict

# A stored call holds the caller's login, so this is also the longest that login is kept.
CALL_LIFE: Final = timedelta(minutes=5)
BUSY_RETRY_AFTER: Final = timedelta(seconds=5)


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


class PlannedCall(_Value):
    """One operation, ready to run once its files arrive. ``input`` holds a part's name where its file goes."""

    op: str
    input: dict[str, Any]
    catalog: str
    authorization: str | None
    trace_id: str | None
    parts: tuple[CallPart, ...]


class IssuedCall(_Value):
    """``secret`` is shown once; nothing the server stores holds it."""

    id: str
    secret: str


class OneShotCallStore(Protocol):
    """Sealed calls by id."""

    def create(self, call_id: str, sealed: bytes, *, life: timedelta) -> None: ...
    def get(self, call_id: str) -> bytes | None: ...

    def remove(self, call_id: str) -> bool:
        """Postcondition: the call is gone. True for the one caller that removed it."""
        ...


class CallGoneError(Exception):
    """Unknown, expired, already used, or a wrong secret. These are not told apart, on purpose."""

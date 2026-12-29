"""Values and ports of the file transfer cleanup."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol


@dataclass(frozen=True, slots=True, kw_only=True)
class Transfer:
    """One parked file."""

    id: str
    expires_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class PurgeResult:
    """What one purge removed. ``longest_overdue`` is how long the most overdue of them had been expired;
    zero when it removed nothing.
    """

    removed: int
    longest_overdue: timedelta


class TransferBlobs(Protocol):
    """Byte storage keyed by name. The storage extension satisfies it."""

    def exists(self, filename: str) -> bool: ...
    def scan(self, path: str) -> list[str]: ...
    def delete(self, filename: str) -> Any: ...


class TransferRepository(Protocol):
    """Transfer rows. Each call owns its session and returns records. ``known`` sees expired ones too."""

    def expired(self, *, now: datetime, limit: int) -> Sequence[Transfer]: ...
    def known(self, *, transfer_ids: Sequence[str]) -> set[str]: ...
    def delete(self, *, transfer_ids: Sequence[str]) -> None: ...

"""The file transfer cleanup: purge what expired, sweep bytes without a row."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Final

from services.file_transfer.contracts import PurgeResult, TransferBlobs, TransferRepository

_STORAGE_PREFIX: Final = "file_transfers/"


class FileTransferService:
    """Precondition: ``now`` returns the time the rows' expiry is compared against.

    Invariant: a transfer's bytes go before its row, so a purge that fails part way leaves the row for the next one.
    """

    def __init__(self, *, transfers: TransferRepository, blobs: TransferBlobs, now: Callable[[], datetime]) -> None:
        self._transfers = transfers
        self._blobs = blobs
        self._now = now

    def purge_expired(self, *, limit: int, workers: int) -> PurgeResult:
        """Postcondition: up to ``limit`` expired transfers, oldest first, are gone with their bytes; up to
        ``workers`` byte deletions run at once. A failure leaves the rest for the next purge.
        """
        now = self._now()
        expired = self._transfers.expired(now=now, limit=limit)
        if expired:
            transfer_ids = [transfer.id for transfer in expired]
            self._delete_bytes_at_once(transfer_ids, workers=workers)
            self._transfers.delete(transfer_ids=transfer_ids)
        overdue = (now - transfer.expires_at for transfer in expired)
        return PurgeResult(removed=len(expired), longest_overdue=max(overdue, default=timedelta(0)))

    def sweep_orphans(self, *, workers: int) -> int:
        """Delete stored bytes whose transfer has no row; returns how many were deleted.

        Precondition: the storage prefix belongs to this module alone. Postcondition: every key under it that
        names no row is gone; up to ``workers`` deletions run at once.
        """
        stored = [key.removeprefix(_STORAGE_PREFIX) for key in self._stored_keys()]
        known = self._transfers.known(transfer_ids=stored)
        orphans = [transfer_id for transfer_id in stored if transfer_id not in known]
        self._delete_bytes_at_once(orphans, workers=workers)
        return len(orphans)

    def _delete_bytes_at_once(self, transfer_ids: Sequence[str], *, workers: int) -> None:
        """Postcondition: no bytes are stored for the transfers; up to ``workers`` deletions run at once, and
        the first failure is raised once the others have finished.
        """
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(self._delete_bytes, transfer_ids))

    def _stored_keys(self) -> list[str]:
        """Postcondition: every storage key under the module's prefix."""
        try:
            keys = self._blobs.scan(_STORAGE_PREFIX)
        except FileNotFoundError:
            # OpenDAL refuses to list a folder that does not exist yet: nothing was ever stored.
            return []
        return [key for key in keys if key.startswith(_STORAGE_PREFIX)]

    def _delete_bytes(self, transfer_id: str) -> None:
        """Postcondition: no bytes are stored for the transfer."""
        key = f"{_STORAGE_PREFIX}{transfer_id}"
        if self._blobs.exists(key):
            self._blobs.delete(key)

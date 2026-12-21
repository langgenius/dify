"""SQL adapter for file transfer rows."""

from collections.abc import Sequence
from datetime import datetime
from typing import Final, override
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from models.file_transfer import FileTransfer
from services.file_transfer import Transfer, TransferRepository

# Ids per query when checking which transfers still have a row; keeps each IN list short.
_KNOWN_CHUNK: Final = 1000


class SQLAlchemyFileTransferRepository(TransferRepository):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def expired(self, *, now: datetime, limit: int) -> Sequence[Transfer]:
        statement = (
            select(FileTransfer)
            .where(FileTransfer.expires_at <= now)
            .order_by(FileTransfer.created_at, FileTransfer.id)
            .limit(limit)
        )
        with self._session_factory() as session:
            return [Transfer(id=row.id, expires_at=row.expires_at) for row in session.scalars(statement)]

    @override
    def known(self, *, transfer_ids: Sequence[str]) -> set[str]:
        """Postcondition: the ids among ``transfer_ids`` that have a row, expired or not; one that is not spelled as
        ids are issued (see ``_is_canonical_uuid``) has none and is not queried. Queried in chunks of
        ``_KNOWN_CHUNK`` ids.
        """
        ids = [transfer_id for transfer_id in transfer_ids if _is_canonical_uuid(transfer_id)]
        chunks = [ids[start : start + _KNOWN_CHUNK] for start in range(0, len(ids), _KNOWN_CHUNK)]
        with self._session_factory() as session:
            return {
                str(found)
                for chunk in chunks
                for found in session.scalars(select(FileTransfer.id).where(FileTransfer.id.in_(chunk)))
            }

    @override
    def delete(self, *, transfer_ids: Sequence[str]) -> None:
        with self._session_factory.begin() as session:
            session.execute(delete(FileTransfer).where(FileTransfer.id.in_(transfer_ids)))


def _is_canonical_uuid(value: str) -> bool:
    """Postcondition: True only for the spelling ids are issued in: lower-case hex with hyphens, as ``str(UUID)``
    writes it. PostgreSQL refuses to compare a UUID column with text that is not a UUID."""
    try:
        parsed = UUID(value)
    except ValueError:
        return False
    return str(parsed) == value

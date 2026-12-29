"""The cleanup of files older versions parked, over real rows and in-memory storage."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.file_transfer import FileTransfer
from repositories.file_transfer_repository import SQLAlchemyFileTransferRepository
from services.file_transfer import FileTransferService

pytestmark = pytest.mark.parametrize("sqlite_session_factory", [[FileTransfer]], indirect=True)

_NOW = datetime(2026, 12, 21, 12, 0, 0)
_WORKERS = 4


@dataclass
class _Blobs:
    files: dict[str, bytes] = field(default_factory=dict)
    broken: set[str] = field(default_factory=set)
    empty_storage: bool = False

    def exists(self, filename: str) -> bool:
        return filename in self.files

    def scan(self, path: str) -> list[str]:
        if self.empty_storage:
            raise FileNotFoundError(path)
        return [name for name in self.files if name.startswith(path)]

    def delete(self, filename: str) -> None:
        if filename in self.broken:
            raise OSError("storage is down")
        del self.files[filename]


@dataclass
class _World:
    factory: sessionmaker[Session]
    blobs: _Blobs = field(default_factory=_Blobs)

    @property
    def service(self) -> FileTransferService:
        repository = SQLAlchemyFileTransferRepository(session_factory=self.factory)
        return FileTransferService(transfers=repository, blobs=self.blobs, now=lambda: _NOW)

    def parked(self, *, expired_for: timedelta, created: int = 0) -> str:
        row = FileTransfer(
            owner_id="owner", token_digest="d" * 64, direction="in", folder=False, expires_at=_NOW - expired_for
        )
        row.created_at = _NOW - timedelta(days=1) + timedelta(seconds=created)
        with self.factory.begin() as session:
            session.add(row)
            session.flush()
            transfer_id = row.id
        self.blobs.files[f"file_transfers/{transfer_id}"] = b"x"
        return transfer_id

    def rows(self) -> set[str]:
        with self.factory() as session:
            return set(session.scalars(select(FileTransfer.id)))

    def stored(self) -> set[str]:
        return {name.removeprefix("file_transfers/") for name in self.blobs.files}


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> _World:
    return _World(sqlite_session_factory)


# spec: file-handling/purge-expired-transfers-and-orphaned-files
def test_purge_removes_rows_and_bytes_of_expired_transfers_and_says_how_overdue(world: _World) -> None:
    world.parked(expired_for=timedelta(0))
    world.parked(expired_for=timedelta(minutes=7))
    live = world.parked(expired_for=timedelta(seconds=-1))

    result = world.service.purge_expired(limit=10, workers=_WORKERS)

    assert (result.removed, result.longest_overdue) == (2, timedelta(minutes=7))
    assert (world.rows(), world.stored()) == ({live}, {live})


def test_purge_stops_at_its_limit_oldest_first_and_nothing_left_is_fine(world: _World) -> None:
    young = world.parked(expired_for=timedelta(minutes=1), created=2)
    world.parked(expired_for=timedelta(minutes=1), created=1)

    world.service.purge_expired(limit=1, workers=_WORKERS)
    assert world.rows() == {young}

    world.blobs.files.clear()
    assert world.service.purge_expired(limit=1, workers=_WORKERS).removed == 1
    assert world.service.purge_expired(limit=1, workers=_WORKERS).longest_overdue == timedelta(0)


def test_a_failed_delete_of_bytes_leaves_the_row_to_the_next_purge(world: _World) -> None:
    stuck = world.parked(expired_for=timedelta(minutes=1))
    world.blobs.broken.add(f"file_transfers/{stuck}")

    with pytest.raises(OSError, match="storage is down"):
        world.service.purge_expired(limit=10, workers=_WORKERS)
    assert (world.rows(), world.stored()) == ({stuck}, {stuck})

    world.blobs.broken.clear()
    world.service.purge_expired(limit=10, workers=_WORKERS)
    assert (world.rows(), world.stored()) == (set(), set())


# spec: file-handling/purge-expired-transfers-and-orphaned-files
def test_the_sweep_deletes_stored_bytes_without_a_row_and_keeps_the_rest(world: _World) -> None:
    kept = world.parked(expired_for=timedelta(seconds=-1))
    for orphan in (str(uuid.uuid4()), kept.upper(), "not-a-uuid"):
        world.blobs.files[f"file_transfers/{orphan}"] = b"x"
    world.blobs.files["upload_files/other"] = b"x"

    assert world.service.sweep_orphans(workers=_WORKERS) == 3
    assert set(world.blobs.files) == {f"file_transfers/{kept}", "upload_files/other"}


def test_the_sweep_of_storage_that_never_held_a_transfer_deletes_nothing(world: _World) -> None:
    world.blobs.empty_storage = True

    assert world.service.sweep_orphans(workers=_WORKERS) == 0

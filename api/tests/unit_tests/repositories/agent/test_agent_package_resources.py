"""How package import registers saved resources.

A plain import registers each batch in a session of its own. An in-place update registers it in the caller's
transaction, so the records commit with the draft, and a blob whose record never commits is deleted.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import Connection, create_engine, event, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from extensions.storage.storage_type import StorageType
from models.enums import CreatorUserRole
from models.model import UploadFile
from models.tools import ToolFile
from repositories.agent.agent_package_resources import (
    SessionAgentPackageResourceRecords,
    SQLAlchemyAgentPackageResourceRepository,
)
from services.agent.package_store import PackageImportedToolFile, PackageImportedUploadFile

TENANT_ID = "tenant-2"
ACCOUNT_ID = "account-1"
CREATED_AT = datetime(2026, 12, 16, 9, 30, tzinfo=UTC).replace(tzinfo=None)

SKILL = PackageImportedToolFile(
    id="11111111-1111-4111-8111-111111111111",
    storage_key="tools/tenant-2/skill.zip",
    name="research.zip",
    size=321,
    mime_type="application/zip",
)
GUIDE = PackageImportedUploadFile(
    id="22222222-2222-4222-8222-222222222222",
    storage_key="upload_files/tenant-2/guide.pdf",
    name="guide.pdf",
    size=2048,
    mime_type="application/pdf",
    extension="pdf",
    content_hash="abc123",
    created_at=CREATED_AT,
)


class _CountingSessionFactory:
    """A real session factory that records how many sessions the repository opens."""

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory
        self.opened = 0

    def __call__(self) -> Session:
        self.opened += 1
        return self._factory()


def _repository(factory: _CountingSessionFactory) -> SQLAlchemyAgentPackageResourceRepository:
    return SQLAlchemyAgentPackageResourceRepository(factory, storage_type=StorageType.OPENDAL)


def test_a_skill_becomes_a_tool_file_row_keeping_the_package_id(sqlite_session_factory: sessionmaker[Session]) -> None:
    _repository(_CountingSessionFactory(sqlite_session_factory)).persist_resources(
        tenant_id=TENANT_ID, account_id=ACCOUNT_ID, files=[SKILL]
    )

    with sqlite_session_factory() as session:
        row = session.get(ToolFile, SKILL.id)
        assert row is not None
        assert (
            row.user_id,
            row.tenant_id,
            row.conversation_id,
            row.file_key,
            row.mimetype,
            row.name,
            row.size,
            row.original_url,
        ) == (ACCOUNT_ID, TENANT_ID, None, SKILL.storage_key, "application/zip", "research.zip", 321, None)


def test_a_file_becomes_an_unused_upload_row_owned_by_the_account(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _repository(_CountingSessionFactory(sqlite_session_factory)).persist_resources(
        tenant_id=TENANT_ID, account_id=ACCOUNT_ID, files=[GUIDE]
    )

    with sqlite_session_factory() as session:
        row = session.get(UploadFile, GUIDE.id)
        assert row is not None
        assert (
            row.tenant_id,
            row.storage_type,
            row.key,
            row.name,
            row.size,
            row.extension,
            row.mime_type,
            row.created_by_role,
            row.created_by,
            row.created_at,
            row.used,
            row.hash,
        ) == (
            TENANT_ID,
            StorageType.OPENDAL,
            GUIDE.storage_key,
            "guide.pdf",
            2048,
            "pdf",
            "application/pdf",
            CreatorUserRole.ACCOUNT,
            ACCOUNT_ID,
            CREATED_AT,
            False,
            "abc123",
        )


def test_each_call_opens_and_commits_its_own_session(sqlite_session_factory: sessionmaker[Session]) -> None:
    factory = _CountingSessionFactory(sqlite_session_factory)

    _repository(factory).persist_resources(tenant_id=TENANT_ID, account_id=ACCOUNT_ID, files=[SKILL, GUIDE])

    assert factory.opened == 1
    with sqlite_session_factory() as other:
        assert other.get(ToolFile, SKILL.id) is not None
        assert other.get(UploadFile, GUIDE.id) is not None


def test_a_failing_batch_leaves_no_rows(sqlite_session_factory: sessionmaker[Session]) -> None:
    duplicate = PackageImportedToolFile(
        id=SKILL.id, storage_key="tools/tenant-2/other.zip", name="other.zip", size=1, mime_type="application/zip"
    )

    with pytest.raises(IntegrityError):
        _repository(_CountingSessionFactory(sqlite_session_factory)).persist_resources(
            tenant_id=TENANT_ID, account_id=ACCOUNT_ID, files=[GUIDE, SKILL, duplicate]
        )

    with sqlite_session_factory() as session:
        assert session.scalars(select(ToolFile.id)).all() == []
        assert session.scalars(select(UploadFile.id)).all() == []


class _Blobs:
    """Records each deleted storage key; ``failing`` keys raise as a broken storage does."""

    def __init__(self, *failing: str) -> None:
        self.failing = set(failing)
        self.deleted: list[str] = []

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        if key in self.failing:
            raise OSError("storage unavailable")


def _join(session: Session, blobs: _Blobs, *files: PackageImportedToolFile | PackageImportedUploadFile) -> None:
    SessionAgentPackageResourceRecords(
        session, storage_type=StorageType.OPENDAL, delete_blob=blobs.delete
    ).persist_resources(tenant_id=TENANT_ID, account_id=ACCOUNT_ID, files=files or [SKILL, GUIDE])


def _rows(factory: sessionmaker[Session]) -> list[str]:
    with factory() as session:
        return [*session.scalars(select(ToolFile.id)), *session.scalars(select(UploadFile.id))]


def test_joined_records_commit_with_the_callers_transaction_and_keep_their_blobs(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    blobs = _Blobs()
    with sqlite_session_factory() as session:
        _join(session, blobs)
        assert _rows(sqlite_session_factory) == []
        session.commit()

    assert _rows(sqlite_session_factory) == [SKILL.id, GUIDE.id]
    assert blobs.deleted == []


@pytest.mark.parametrize("end", [Session.rollback, Session.close], ids=["rollback", "close"])
def test_joined_records_that_never_commit_delete_their_blobs(
    sqlite_session_factory: sessionmaker[Session], end: object
) -> None:
    blobs = _Blobs()
    session = sqlite_session_factory()
    _join(session, blobs)
    session.flush()
    assert callable(end)

    end(session)
    session.close()

    assert _rows(sqlite_session_factory) == []
    assert blobs.deleted == [SKILL.storage_key, GUIDE.storage_key]


# Each savepoint test flushes a record first: SQLite's driver only opens the outer transaction on a write, and a
# savepoint released outside one would commit on its own.
def test_files_that_cannot_be_registered_delete_their_blobs() -> None:
    blobs = _Blobs()
    session = Session(create_engine("sqlite:////nonexistent-folder/none.db"))

    with pytest.raises(OperationalError):
        _join(session, blobs)

    assert blobs.deleted == [SKILL.storage_key, GUIDE.storage_key]


def test_a_released_savepoint_is_not_a_commit(sqlite_session_factory: sessionmaker[Session]) -> None:
    blobs = _Blobs()
    with sqlite_session_factory() as session:
        _join(session, blobs, SKILL)
        session.flush()
        with session.begin_nested():
            _join(session, blobs, GUIDE)
        assert blobs.deleted == []
        session.rollback()

    assert _rows(sqlite_session_factory) == []
    assert blobs.deleted == [SKILL.storage_key, GUIDE.storage_key]


def test_a_rolled_back_savepoint_deletes_its_blobs_and_the_outer_commit_keeps_the_rest(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    blobs = _Blobs()
    with sqlite_session_factory() as session:
        _join(session, blobs, SKILL)
        session.flush()
        savepoint = session.begin_nested()
        _join(session, blobs, GUIDE)
        session.flush()
        savepoint.rollback()
        assert blobs.deleted == [GUIDE.storage_key]
        session.commit()

    assert _rows(sqlite_session_factory) == [SKILL.id]
    assert blobs.deleted == [GUIDE.storage_key]


def test_a_commit_listener_that_raises_does_not_delete_committed_blobs(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    def fail(_session: Session) -> None:
        raise RuntimeError("listener failed")

    blobs = _Blobs()
    with sqlite_session_factory() as session:
        event.listen(session, "after_commit", fail)
        _join(session, blobs)
        with pytest.raises(RuntimeError, match="listener failed"):
            session.commit()

    assert _rows(sqlite_session_factory) == [SKILL.id, GUIDE.id]
    assert blobs.deleted == []


def test_blobs_are_kept_when_nobody_knows_whether_the_commit_went_through(
    sqlite_session_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    def lose_the_answer(_connection: Connection) -> None:
        raise OSError("connection lost")

    blobs = _Blobs()
    with sqlite_session_factory() as session:
        _join(session, blobs)
        session.flush()
        event.listen(session.connection(), "commit", lose_the_answer)
        with pytest.raises(OSError, match="connection lost"):
            session.commit()
        session.rollback()

    assert blobs.deleted == []
    assert SKILL.storage_key in caplog.text
    assert GUIDE.storage_key in caplog.text


def test_a_flush_that_fails_inside_the_commit_deletes_the_blobs(sqlite_session_factory: sessionmaker[Session]) -> None:
    blobs = _Blobs()
    with sqlite_session_factory() as session:
        _join(session, blobs, SKILL)
        session.commit()
    with sqlite_session_factory() as session:
        _join(session, blobs, SKILL)
        with pytest.raises(IntegrityError):
            session.commit()

    assert blobs.deleted == [SKILL.storage_key]


def test_a_reused_session_deletes_only_what_its_ended_transaction_left(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    blobs = _Blobs()
    with sqlite_session_factory() as session:
        _join(session, blobs)
        session.rollback()
        deleted_by_rollback = list(blobs.deleted)
        _join(session, blobs)
        session.commit()

    assert deleted_by_rollback == [SKILL.storage_key, GUIDE.storage_key]
    assert blobs.deleted == deleted_by_rollback
    assert _rows(sqlite_session_factory) == [SKILL.id, GUIDE.id]


def test_a_blob_storage_cannot_delete_is_left_and_the_rest_are_still_deleted(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    blobs = _Blobs(SKILL.storage_key)
    with sqlite_session_factory() as session:
        _join(session, blobs)
        session.rollback()

    assert blobs.deleted == [SKILL.storage_key, GUIDE.storage_key]

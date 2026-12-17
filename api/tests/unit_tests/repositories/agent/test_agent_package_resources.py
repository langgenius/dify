"""Golden: how package import registers saved resources today, before it joins the caller's transaction.

``persist_resources`` opens its own session and commits on its own. The package import will move to one
transaction; these tests pin the rows it writes and its current transaction boundary.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from extensions.storage.storage_type import StorageType
from models.enums import CreatorUserRole
from models.model import UploadFile
from models.tools import ToolFile
from repositories.agent.agent_package_resources import SQLAlchemyAgentPackageResourceRepository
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

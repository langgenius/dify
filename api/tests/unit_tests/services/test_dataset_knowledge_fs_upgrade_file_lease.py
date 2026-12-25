from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from models.dataset import Document, SegmentAttachmentBinding
from models.enums import CreatorUserRole, DataSourceType, DocumentCreatedFrom, IndexingStatus
from models.knowledge_fs import (
    KnowledgeFSUpgradeFileLease,
    KnowledgeFSUpgradeFileLeaseStatus,
    KnowledgeFSUpgradeJob,
)
from models.model import UploadFile
from repositories.file.upload_file_repository import (
    UploadFileRepository,
    lock_and_validate_owned_upload_files_in_session,
)
from repositories.knowledge.upgrades.file_leases import (
    SQLAlchemyUpgradeFileCleanup,
    release_upgrade_file_lease,
    reserve_upgrade_file_cleanup,
)
from services.errors.file import UploadFileReferenceNotFoundError
from services.file_adapters import build_upload_file_reclaimer
from services.knowledge.upgrades.application import cleanup_deferred_upgrade_files

_TENANT_ID = "00000000-0000-0000-0000-000000000001"
_ACCOUNT_ID = "00000000-0000-0000-0000-000000000002"
_DATASET_ID = "00000000-0000-0000-0000-000000000003"
_ACTIVE_FILE_ID = "00000000-0000-0000-0000-000000000004"
_EXPIRED_FILE_ID = "00000000-0000-0000-0000-000000000005"


def _cleanup_store(sessions: sessionmaker[Session], delete: Callable[[str], None]) -> SQLAlchemyUpgradeFileCleanup:
    reclaimer = build_upload_file_reclaimer(
        session_factory=sessions, files=UploadFileRepository(session_factory=sessions)
    )
    return SQLAlchemyUpgradeFileCleanup(sessions, reclaimer, delete)


def test_only_active_unexpired_source_files_are_protected(sqlite_session_factory: sessionmaker[Session]) -> None:
    now = naive_utc_now()
    job = KnowledgeFSUpgradeJob(
        tenant_id=_TENANT_ID,
        old_dataset_id=_DATASET_ID,
        requested_by_account_id=_ACCOUNT_ID,
        owner_account_id=_ACCOUNT_ID,
        idempotency_key="upgrade-lease-test",
        snapshot_at=now,
        config_snapshot={},
        permission_snapshot={},
        app_binding_snapshot=[],
        tag_ids_snapshot=[],
    )
    with sqlite_session_factory.begin() as session:
        session.add(job)
        session.flush()
        session.add_all(
            [
                KnowledgeFSUpgradeFileLease(
                    job_id=job.id,
                    old_upload_file_id=_ACTIVE_FILE_ID,
                    expires_at=now + timedelta(minutes=1),
                ),
                KnowledgeFSUpgradeFileLease(
                    job_id=job.id,
                    old_upload_file_id=_EXPIRED_FILE_ID,
                    expires_at=now - timedelta(seconds=1),
                    status=KnowledgeFSUpgradeFileLeaseStatus.ACTIVE,
                ),
            ]
        )

    with sqlite_session_factory() as session:
        assert reserve_upgrade_file_cleanup(
            session,
            [_ACTIVE_FILE_ID, _EXPIRED_FILE_ID],
            now=now,
        ) == {_ACTIVE_FILE_ID}


def test_cleanup_request_is_persisted_on_every_active_lease(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    now = naive_utc_now()
    jobs = [
        KnowledgeFSUpgradeJob(
            tenant_id=_TENANT_ID,
            old_dataset_id=f"00000000-0000-0000-0000-00000000001{index}",
            requested_by_account_id=_ACCOUNT_ID,
            owner_account_id=_ACCOUNT_ID,
            idempotency_key=f"upgrade-cleanup-request-{index}",
            snapshot_at=now,
            config_snapshot={},
            permission_snapshot={},
            app_binding_snapshot=[],
            tag_ids_snapshot=[],
        )
        for index in range(2)
    ]
    with sqlite_session_factory.begin() as session:
        session.add_all(jobs)
        session.flush()
        leases = [
            KnowledgeFSUpgradeFileLease(
                job_id=job.id,
                old_upload_file_id=_ACTIVE_FILE_ID,
                expires_at=now + timedelta(minutes=1),
            )
            for job in jobs
        ]
        session.add_all(leases)

    with sqlite_session_factory.begin() as session:
        assert reserve_upgrade_file_cleanup(session, [_ACTIVE_FILE_ID], now=now) == {_ACTIVE_FILE_ID}

    with sqlite_session_factory() as session:
        persisted = list(session.query(KnowledgeFSUpgradeFileLease).filter_by(old_upload_file_id=_ACTIVE_FILE_ID))
        assert len(persisted) == 2
        assert all(lease.cleanup_requested_at == now for lease in persisted)


def test_last_lease_release_deletes_deferred_orphan_file(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    now = naive_utc_now()
    job = KnowledgeFSUpgradeJob(
        tenant_id=_TENANT_ID,
        old_dataset_id=_DATASET_ID,
        requested_by_account_id=_ACCOUNT_ID,
        owner_account_id=_ACCOUNT_ID,
        idempotency_key="upgrade-deferred-file-cleanup",
        snapshot_at=now,
        config_snapshot={},
        permission_snapshot={},
        app_binding_snapshot=[],
        tag_ids_snapshot=[],
    )
    upload_file = UploadFile(
        tenant_id=_TENANT_ID,
        storage_type=StorageType.LOCAL,
        key=f"upload_files/{_TENANT_ID}/orphan.txt",
        name="orphan.txt",
        size=10,
        extension="txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=_ACCOUNT_ID,
        created_at=now,
        used=False,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([job, upload_file])
        session.flush()
        lease = KnowledgeFSUpgradeFileLease(
            job_id=job.id,
            old_upload_file_id=upload_file.id,
            expires_at=now + timedelta(minutes=1),
            cleanup_requested_at=now,
        )
        session.add(lease)

    attempted: list[str] = []

    def fail(key: str) -> None:
        attempted.append(key)
        raise OSError("storage offline")

    store = _cleanup_store(sqlite_session_factory, fail)
    with sqlite_session_factory() as session:
        release_upgrade_file_lease(session, job_id=job.id, upload_file_id=upload_file.id, now=now)
        session.rollback()
    assert cleanup_deferred_upgrade_files(store, now=now) == 0
    assert not attempted
    with sqlite_session_factory.begin() as session:
        assert session.get(UploadFile, upload_file.id) is not None
        release_upgrade_file_lease(session, job_id=job.id, upload_file_id=upload_file.id, now=now)

    assert cleanup_deferred_upgrade_files(store, now=now) == 1
    with sqlite_session_factory() as session:
        assert session.get_one(KnowledgeFSUpgradeFileLease, lease.id).pending_blob_key == upload_file.key
    retry = _cleanup_store(sqlite_session_factory, attempted.append)
    assert cleanup_deferred_upgrade_files(retry, now=now + timedelta(minutes=1)) == 0
    assert attempted == [upload_file.key, upload_file.key]
    with sqlite_session_factory() as session:
        persisted = session.get_one(KnowledgeFSUpgradeFileLease, lease.id)
        assert persisted.status is KnowledgeFSUpgradeFileLeaseStatus.RELEASED
        assert persisted.cleanup_requested_at is None
        with pytest.raises(UploadFileReferenceNotFoundError):
            lock_and_validate_owned_upload_files_in_session(
                session, tenant_id=_TENANT_ID, upload_file_ids=[upload_file.id]
            )


@pytest.mark.parametrize("reference", ["document", "attachment"])
def test_lease_release_keeps_file_with_another_knowledge_reference(
    sqlite_session_factory: sessionmaker[Session],
    reference: str,
) -> None:
    now = naive_utc_now()
    job = KnowledgeFSUpgradeJob(
        tenant_id=_TENANT_ID,
        old_dataset_id=_DATASET_ID,
        requested_by_account_id=_ACCOUNT_ID,
        owner_account_id=_ACCOUNT_ID,
        idempotency_key="upgrade-shared-legacy-file",
        snapshot_at=now,
        config_snapshot={},
        permission_snapshot={},
        app_binding_snapshot=[],
        tag_ids_snapshot=[],
    )
    upload_file = UploadFile(
        tenant_id=_TENANT_ID,
        storage_type=StorageType.LOCAL,
        key=f"upload_files/{_TENANT_ID}/shared.txt",
        name="shared.txt",
        size=10,
        extension="txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=_ACCOUNT_ID,
        created_at=now,
        used=False,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([job, upload_file])
        session.flush()
        document = Document(
            tenant_id=_TENANT_ID,
            dataset_id="00000000-0000-0000-0000-000000000020",
            position=1,
            data_source_type=DataSourceType.UPLOAD_FILE,
            data_source_info=f'{{"upload_file_id":"{upload_file.id}"}}',
            batch="shared-file-test",
            name="shared.txt",
            created_from=DocumentCreatedFrom.WEB,
            created_by=_ACCOUNT_ID,
            enabled=True,
            archived=False,
            indexing_status=IndexingStatus.COMPLETED,
        )
        lease = KnowledgeFSUpgradeFileLease(
            job_id=job.id,
            old_upload_file_id=upload_file.id,
            expires_at=now + timedelta(minutes=1),
            cleanup_requested_at=now,
        )
        session.add(lease)
        if reference == "document":
            session.add(document)
        else:
            session.add(
                SegmentAttachmentBinding(
                    tenant_id=_TENANT_ID,
                    dataset_id=_DATASET_ID,
                    document_id="00000000-0000-0000-0000-000000000020",
                    segment_id="00000000-0000-0000-0000-000000000021",
                    attachment_id=upload_file.id,
                )
            )

    with sqlite_session_factory.begin() as session:
        release_upgrade_file_lease(session, job_id=job.id, upload_file_id=upload_file.id, now=now)
    deleted: list[str] = []
    assert cleanup_deferred_upgrade_files(_cleanup_store(sqlite_session_factory, deleted.append), now=now) == 0
    assert not deleted
    assert _cleanup_store(sqlite_session_factory, deleted.append).pending_cleanup(
        limit=1, now=now + timedelta(minutes=1)
    ) == [upload_file.id]
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, upload_file.id) is not None


def test_expired_lease_sweeper_deletes_deferred_orphan_file(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    now = naive_utc_now()
    job = KnowledgeFSUpgradeJob(
        tenant_id=_TENANT_ID,
        old_dataset_id=_DATASET_ID,
        requested_by_account_id=_ACCOUNT_ID,
        owner_account_id=_ACCOUNT_ID,
        idempotency_key="upgrade-expired-file-cleanup",
        snapshot_at=now,
        config_snapshot={},
        permission_snapshot={},
        app_binding_snapshot=[],
        tag_ids_snapshot=[],
    )
    upload_file = UploadFile(
        tenant_id=_TENANT_ID,
        storage_type=StorageType.LOCAL,
        key=f"upload_files/{_TENANT_ID}/expired-orphan.txt",
        name="expired-orphan.txt",
        size=10,
        extension="txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=_ACCOUNT_ID,
        created_at=now,
        used=False,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all([job, upload_file])
        session.flush()
        lease = KnowledgeFSUpgradeFileLease(
            job_id=job.id,
            old_upload_file_id=upload_file.id,
            expires_at=now - timedelta(seconds=1),
            cleanup_requested_at=now - timedelta(minutes=1),
        )
        session.add(lease)

    deleted: list[str] = []
    assert cleanup_deferred_upgrade_files(_cleanup_store(sqlite_session_factory, deleted.append), now=now) == 1
    assert deleted == [upload_file.key]
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, upload_file.id) is None
        persisted_lease = session.get(KnowledgeFSUpgradeFileLease, lease.id)
        assert persisted_lease is not None
        assert persisted_lease.status is KnowledgeFSUpgradeFileLeaseStatus.EXPIRED


def test_database_failure_does_not_starve_other_files(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    now = naive_utc_now()
    with sqlite_session_factory.begin() as session:
        job = KnowledgeFSUpgradeJob(
            tenant_id=_TENANT_ID,
            old_dataset_id=_DATASET_ID,
            requested_by_account_id=_ACCOUNT_ID,
            owner_account_id=_ACCOUNT_ID,
            idempotency_key="fair",
            snapshot_at=now,
            config_snapshot={},
            permission_snapshot={},
            app_binding_snapshot=[],
            tag_ids_snapshot=[],
        )
        session.add(job)
        session.flush()
        for index, file_id in enumerate((_ACTIVE_FILE_ID, _EXPIRED_FILE_ID)):
            session.add(
                KnowledgeFSUpgradeFileLease(
                    job_id=job.id,
                    old_upload_file_id=file_id,
                    status=KnowledgeFSUpgradeFileLeaseStatus.RELEASED,
                    expires_at=now,
                    cleanup_requested_at=now - timedelta(minutes=2 - index),
                )
            )
    store = _cleanup_store(sqlite_session_factory, lambda _key: None)
    original = store.cleanup_file

    def fail_first(file_id: str, now: datetime) -> bool:
        if file_id == _ACTIVE_FILE_ID:
            raise RuntimeError("database error")
        return original(file_id, now)

    monkeypatch.setattr(store, "cleanup_file", fail_first)
    assert cleanup_deferred_upgrade_files(store, now=now, limit=2) == 0
    assert store.pending_cleanup(now=now, limit=5) == []
    assert store.pending_cleanup(now=now + timedelta(minutes=1), limit=5) == [_ACTIVE_FILE_ID]

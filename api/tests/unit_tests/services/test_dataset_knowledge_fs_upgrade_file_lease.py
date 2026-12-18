from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, SessionTransaction, SessionTransactionOrigin, sessionmaker

from configs import dify_config
from extensions.ext_storage import storage as upload_storage
from extensions.storage.opendal_storage import OpenDALStorage
from extensions.storage.storage_type import StorageType
from libs.datetime_utils import naive_utc_now
from models.dataset import Document
from models.enums import CreatorUserRole, DataSourceType, DocumentCreatedFrom, IndexingStatus
from models.knowledge_fs import (
    KnowledgeFSUpgradeFileLease,
    KnowledgeFSUpgradeFileLeaseStatus,
    KnowledgeFSUpgradeJob,
)
from models.model import UploadFile
from services.dataset_knowledge_fs_upgrade_file_lease import (
    active_upgrade_file_ids,
    cleanup_deferred_upgrade_files,
    release_upgrade_file_lease,
    reserve_upgrade_file_cleanup,
)
from tests.helpers.unit.model_factories import make_upload_file

_TENANT_ID = "00000000-0000-0000-0000-000000000001"
_ACCOUNT_ID = "00000000-0000-0000-0000-000000000002"
_DATASET_ID = "00000000-0000-0000-0000-000000000003"
_ACTIVE_FILE_ID = "00000000-0000-0000-0000-000000000004"
_EXPIRED_FILE_ID = "00000000-0000-0000-0000-000000000005"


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
        assert active_upgrade_file_ids(
            session,
            [_ACTIVE_FILE_ID, _EXPIRED_FILE_ID],
            now=now,
        ) == {_ACTIVE_FILE_ID}


def _make_upgrade_jobs(now: datetime, count: int) -> list[KnowledgeFSUpgradeJob]:
    """Build unsaved jobs for distinct datasets sharing a source file in the same tenant."""
    return [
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
        for index in range(count)
    ]


@pytest.mark.parametrize("enabled", [False, True])
def test_cleanup_request_is_persisted_on_every_active_lease_only_when_enabled(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", enabled)
    now = naive_utc_now()
    jobs = _make_upgrade_jobs(now, 2)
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
        assert all(lease.cleanup_requested_at == (now if enabled else None) for lease in persisted)


@pytest.mark.parametrize("enabled", [False, True])
def test_last_lease_release_respects_reclamation_setting(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", enabled)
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

    with patch("services.dataset_knowledge_fs_upgrade_file_lease.storage") as storage:
        assert cleanup_deferred_upgrade_files(sqlite_session_factory, now=now) == 0
        storage.delete.assert_not_called()
        with sqlite_session_factory.begin() as session:
            assert (
                release_upgrade_file_lease(
                    session,
                    job_id=job.id,
                    upload_file_id=upload_file.id,
                    now=now,
                )
                is enabled
            )

    if enabled:
        storage.delete.assert_called_once_with(upload_file.key)
    else:
        storage.delete.assert_not_called()
    with sqlite_session_factory() as session:
        assert (session.get(UploadFile, upload_file.id) is None) is enabled
        persisted_lease = session.get(KnowledgeFSUpgradeFileLease, lease.id)
        assert persisted_lease is not None
        assert persisted_lease.status is KnowledgeFSUpgradeFileLeaseStatus.RELEASED
        assert persisted_lease.cleanup_requested_at == now


@pytest.mark.usefixtures("enable_online_upload_file_reclamation")
def test_lease_release_keeps_file_referenced_by_another_legacy_document(
    sqlite_session_factory: sessionmaker[Session],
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
        session.add_all([document, lease])

    with patch("services.dataset_knowledge_fs_upgrade_file_lease.storage") as storage:
        with sqlite_session_factory.begin() as session:
            assert (
                release_upgrade_file_lease(
                    session,
                    job_id=job.id,
                    upload_file_id=upload_file.id,
                    now=now,
                )
                is False
            )

    storage.delete.assert_not_called()
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, upload_file.id) is not None


@pytest.mark.parametrize("enabled", [False, True])
def test_expired_lease_sweeper_respects_reclamation_setting(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    enabled: bool,
) -> None:
    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", enabled)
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

    with patch("services.dataset_knowledge_fs_upgrade_file_lease.storage") as storage:
        assert cleanup_deferred_upgrade_files(sqlite_session_factory, now=now) == int(enabled)

    if enabled:
        storage.delete.assert_called_once_with(upload_file.key)
    else:
        storage.delete.assert_not_called()
    with sqlite_session_factory() as session:
        assert (session.get(UploadFile, upload_file.id) is None) is enabled
        persisted_lease = session.get(KnowledgeFSUpgradeFileLease, lease.id)
        assert persisted_lease is not None
        assert persisted_lease.status is KnowledgeFSUpgradeFileLeaseStatus.EXPIRED
        assert persisted_lease.cleanup_requested_at == now - timedelta(minutes=1)


@pytest.mark.parametrize("blocked", [False, True], ids=["cross-job-expiry", "unexpired-lease-blocks"])
def test_paused_sweeper_checks_all_jobs_sharing_a_file(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    blocked: bool,
) -> None:
    """An earlier job's cleanup request allows expiry only after every job's protection ends."""
    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", False)
    blobs = OpenDALStorage(scheme="fs", root=str(tmp_path))
    monkeypatch.setattr(upload_storage, "storage_runner", blobs, raising=False)
    now = naive_utc_now()
    requested_at = now - timedelta(minutes=2)
    jobs = _make_upgrade_jobs(requested_at, 3 if blocked else 2)
    upload = make_upload_file(file_id=_ACTIVE_FILE_ID, tenant_id=_TENANT_ID, key=f"uploads/{_ACTIVE_FILE_ID}")
    blobs.save(upload.key, b"retained")
    with sqlite_session_factory.begin() as session:
        session.add_all([upload, *jobs])
        session.flush()
        released = KnowledgeFSUpgradeFileLease(
            job_id=jobs[0].id,
            old_upload_file_id=upload.id,
            status=KnowledgeFSUpgradeFileLeaseStatus.RELEASED,
            cleanup_requested_at=requested_at,
            released_at=now - timedelta(minutes=1),
            expires_at=now + timedelta(minutes=1),
        )
        overdue = KnowledgeFSUpgradeFileLease(
            job_id=jobs[1].id,
            old_upload_file_id=upload.id,
            expires_at=now - timedelta(seconds=1),
        )
        session.add_all([released, overdue])
        if blocked:
            session.add(
                KnowledgeFSUpgradeFileLease(
                    job_id=jobs[2].id,
                    old_upload_file_id=upload.id,
                    expires_at=now + timedelta(minutes=1),
                )
            )

    assert cleanup_deferred_upgrade_files(sqlite_session_factory, now=now) == 0
    with sqlite_session_factory() as session:
        request = session.get_one(KnowledgeFSUpgradeFileLease, released.id)
        assert request.status is KnowledgeFSUpgradeFileLeaseStatus.RELEASED
        assert request.cleanup_requested_at == requested_at
        other = session.get_one(KnowledgeFSUpgradeFileLease, overdue.id)
        assert other.status is (
            KnowledgeFSUpgradeFileLeaseStatus.ACTIVE if blocked else KnowledgeFSUpgradeFileLeaseStatus.EXPIRED
        )
        assert other.cleanup_requested_at is None
        assert active_upgrade_file_ids(session, [upload.id], now=now) == ({upload.id} if blocked else set())
        assert blobs.load_once(session.get_one(UploadFile, upload.id).key) == b"retained"


@pytest.mark.parametrize("terminal_history", [False, True], ids=["repeat-polls", "full-terminal-batch"])
def test_paused_sweeper_locks_only_files_needing_expiry_once(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    terminal_history: bool,
) -> None:
    """Only the first poll may lock the expired active lease, even behind a full batch of terminal requests."""
    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", False)
    blobs = OpenDALStorage(scheme="fs", root=str(tmp_path))
    monkeypatch.setattr(upload_storage, "storage_runner", blobs, raising=False)
    now = naive_utc_now()
    requested_at = now - timedelta(minutes=1)
    job = KnowledgeFSUpgradeJob(
        tenant_id=_TENANT_ID,
        old_dataset_id=_DATASET_ID,
        requested_by_account_id=_ACCOUNT_ID,
        owner_account_id=_ACCOUNT_ID,
        idempotency_key="paused-sweep",
        snapshot_at=requested_at,
        config_snapshot={},
        permission_snapshot={},
        app_binding_snapshot=[],
        tag_ids_snapshot=[],
    )
    statuses = (
        [KnowledgeFSUpgradeFileLeaseStatus.RELEASED, KnowledgeFSUpgradeFileLeaseStatus.EXPIRED]
        if terminal_history
        else []
    )
    statuses.append(KnowledgeFSUpgradeFileLeaseStatus.ACTIVE)
    leases: list[KnowledgeFSUpgradeFileLease] = []
    with sqlite_session_factory.begin() as session:
        session.add(job)
        session.flush()
        for index, status in enumerate(statuses):
            file_id = f"00000000-0000-0000-0000-00000000001{index}"
            upload = make_upload_file(file_id=file_id, tenant_id=_TENANT_ID, key=f"uploads/{file_id}")
            blobs.save(upload.key, b"retained")
            lease = KnowledgeFSUpgradeFileLease(
                job_id=job.id,
                old_upload_file_id=file_id,
                status=status,
                expires_at=now,
                cleanup_requested_at=requested_at,
            )
            session.add_all([upload, lease])
            leases.append(lease)

    caplog.set_level(logging.INFO, logger="services.dataset_knowledge_fs_upgrade_file_lease")
    assert cleanup_deferred_upgrade_files(sqlite_session_factory, now=now, limit=2) == 0
    assert caplog.messages == [f"Upgrade file reclamation deferred upload_file_id={leases[-1].old_upload_file_id}"]
    caplog.clear()

    def check_transaction(_session: Session, transaction: SessionTransaction) -> None:
        assert transaction.origin == SessionTransactionOrigin.AUTOBEGIN

    statements: list[str] = []

    def record_statement(state: ORMExecuteState) -> None:
        statements.append(str(state.statement))

    event.listen(sqlite_session_factory, "after_transaction_create", check_transaction)
    event.listen(sqlite_session_factory, "do_orm_execute", record_statement)
    try:
        for seconds in (15, 30):
            assert (
                cleanup_deferred_upgrade_files(sqlite_session_factory, now=now + timedelta(seconds=seconds), limit=2)
                == 0
            )
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", record_statement)
        event.remove(sqlite_session_factory, "after_transaction_create", check_transaction)
    assert len(statements) == 2
    assert all(sql.startswith("SELECT") and "FOR UPDATE" not in sql for sql in statements)
    assert not caplog.messages

    with sqlite_session_factory() as session:
        for lease in leases:
            persisted = session.get_one(KnowledgeFSUpgradeFileLease, lease.id)
            if lease.status == KnowledgeFSUpgradeFileLeaseStatus.ACTIVE:
                assert persisted.status == KnowledgeFSUpgradeFileLeaseStatus.EXPIRED
            else:
                assert persisted.status == lease.status
            assert persisted.cleanup_requested_at == requested_at
            upload = session.get_one(UploadFile, lease.old_upload_file_id)
            assert blobs.load_once(upload.key) == b"retained"

    monkeypatch.setattr(dify_config, "ENABLE_ONLINE_UPLOAD_FILE_RECLAMATION", True)
    assert cleanup_deferred_upgrade_files(sqlite_session_factory, now=now) == len(leases)

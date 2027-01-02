"""Regression coverage for upload-file maintenance commands."""

import pytest
from click.testing import CliRunner
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from commands import storage
from extensions.storage.storage_type import StorageType
from models.dataset import SegmentAttachmentBinding
from models.model import UploadFile
from tests.helpers.unit.model_factories import make_upload_file


def test_clear_orphaned_file_records_keeps_files_used_as_segment_attachments(
    sqlite_session: Session,
    sqlite_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retained_upload = make_upload_file(
        file_id="0198a6b2-6e4c-7c3a-9d1e-2f3b4c5d6e7f",
        tenant_id="tenant-1",
        key="upload_files/tenant-1/retained.png",
    )
    orphaned_upload = make_upload_file(
        file_id="0198a6b2-6e4c-7c3a-9d1e-2f3b4c5d6e80",
        tenant_id="tenant-1",
        key="upload_files/tenant-1/orphaned.png",
    )
    binding = SegmentAttachmentBinding(
        tenant_id="tenant-1",
        dataset_id="dataset-1",
        document_id="document-1",
        segment_id="segment-1",
        attachment_id=retained_upload.id,
    )
    sqlite_session.add_all([retained_upload, orphaned_upload, binding])
    sqlite_session.commit()
    retained_upload_id = retained_upload.id
    orphaned_upload_id = orphaned_upload.id
    binding_id = binding.id
    monkeypatch.setattr(type(storage.db), "engine", property(lambda _db: sqlite_engine))

    result = CliRunner().invoke(storage.clear_orphaned_file_records, ["--force"])

    assert result.exit_code == 0, result.output
    sqlite_session.expire_all()
    assert sqlite_session.get(UploadFile, retained_upload_id) is not None
    assert sqlite_session.get(UploadFile, orphaned_upload_id) is None
    assert sqlite_session.get(SegmentAttachmentBinding, binding_id) is not None


def test_migrate_oss_updates_storage_type_with_an_owned_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    upload = make_upload_file(
        file_id="migrate-upload",
        tenant_id="tenant-1",
        key="upload_files/tenant-1/migrate.txt",
        storage_type=StorageType.LOCAL,
    )
    sqlite_session.add(upload)
    sqlite_session.commit()

    updated = storage._update_upload_file_storage_types(
        sqlite_session_factory,
        source_storage_type=StorageType.LOCAL,
        target_storage_type=StorageType.S3,
        keys=[upload.key],
    )

    assert updated == 1
    sqlite_session.expire_all()
    migrated_upload = sqlite_session.get(UploadFile, upload.id)
    assert migrated_upload is not None
    assert migrated_upload.storage_type == StorageType.S3


def test_migrate_oss_reports_zero_when_no_upload_files_match(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    upload = make_upload_file(
        file_id="migrate-upload-unmatched",
        tenant_id="tenant-1",
        key="upload_files/tenant-1/existing.txt",
        storage_type=StorageType.LOCAL,
    )
    sqlite_session.add(upload)
    sqlite_session.commit()

    updated = storage._update_upload_file_storage_types(
        sqlite_session_factory,
        source_storage_type=StorageType.LOCAL,
        target_storage_type=StorageType.S3,
        keys=["upload_files/tenant-1/missing.txt"],
    )

    assert updated == 0
    sqlite_session.expire_all()
    unchanged_upload = sqlite_session.get(UploadFile, upload.id)
    assert unchanged_upload is not None
    assert unchanged_upload.storage_type == StorageType.LOCAL


def test_migrate_oss_rolls_back_when_storage_type_update_fails(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    upload = make_upload_file(
        file_id="migrate-upload-rollback",
        tenant_id="tenant-1",
        key="upload_files/tenant-1/rollback.txt",
        storage_type=StorageType.LOCAL,
    )
    sqlite_session.add(upload)
    sqlite_session.commit()

    with sqlite_engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TRIGGER fail_upload_file_storage_type_update
            BEFORE UPDATE OF storage_type ON upload_files
            BEGIN
                SELECT RAISE(ABORT, 'forced update failure');
            END;
            """
        )

    with pytest.raises(IntegrityError, match="forced update failure"):
        storage._update_upload_file_storage_types(
            sqlite_session_factory,
            source_storage_type=StorageType.LOCAL,
            target_storage_type=StorageType.S3,
            keys=[upload.key],
        )

    sqlite_session.expire_all()
    unchanged_upload = sqlite_session.get(UploadFile, upload.id)
    assert unchanged_upload is not None
    assert unchanged_upload.storage_type == StorageType.LOCAL

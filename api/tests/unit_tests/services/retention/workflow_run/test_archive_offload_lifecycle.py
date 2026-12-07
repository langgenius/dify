import hashlib
import json
from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import override
from uuid import uuid4

import click
import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from commands.storage import clear_orphaned_file_records, remove_orphaned_files_on_storage
from extensions.ext_database import db
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from extensions.storage.storage_type import StorageType
from models.enums import CreatorUserRole, ExecutionOffLoadType
from models.model import UploadFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionStatus,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowRunArchiveBundle,
)
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from repositories.workflow_run_archive_repository import WorkflowRunArchiveBundleQueryRepository
from services.retention.workflow_run import bundle_archive_maintenance, offload_archive
from services.retention.workflow_run.archive_bundle_index import (
    WorkflowRunArchiveBundleIndexBackfill,
    decode_archive_bundle_manifest,
    upsert_archive_bundle_index_from_manifest,
)
from services.retention.workflow_run.archive_paid_plan_workflow_run import WorkflowRunArchiver
from services.retention.workflow_run.bundle_archive_maintenance import WorkflowRunBundleArchiveMaintenance
from services.retention.workflow_run.constants import OFFLOAD_FILES_TABLE
from tests.unit_tests.services.retention.workflow_run.test_archive_deletion import MemoryStorage
from tests.unit_tests.services.retention.workflow_run.test_archive_download_preparation import (
    TENANT_ID,
)
from tests.unit_tests.services.retention.workflow_run.test_archive_paid_plan_workflow_run import _run


class ArchiveStore(MemoryStorage):
    """Serve the archive through the same existence and streaming interfaces as object storage."""

    @override
    def object_exists(self, key: str) -> bool:
        return key in self.objects

    @override
    def get_object_stream(self, key: str) -> Generator[bytes]:
        yield self.get_object(key)


@dataclass
class OffloadedRun:
    run: WorkflowRun
    node: WorkflowNodeExecutionModel
    upload: UploadFile
    text: str

    @classmethod
    def create(cls, sessions: sessionmaker[Session], text: str) -> "OffloadedRun":
        run = _run(str(uuid4()))
        run.tenant_id = TENANT_ID
        run.app_id, run.workflow_id, run.created_by = (str(uuid4()) for _ in range(3))
        node = WorkflowNodeExecutionModel(
            tenant_id=TENANT_ID,
            app_id=run.app_id,
            workflow_id=run.workflow_id,
            workflow_run_id=run.id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
            index=1,
            node_id="code",
            node_type="code",
            title="Code",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=run.created_by,
            outputs='{"text":"preview"}',
        )
        raw = json.dumps({"text": text}, ensure_ascii=False).encode()
        upload = UploadFile(
            tenant_id=TENANT_ID,
            storage_type=StorageType.OPENDAL,
            key=f"upload_files/{TENANT_ID}/{uuid4()}.json",
            name="output.json",
            size=len(raw),
            extension="json",
            mime_type="application/json",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=run.created_by,
            created_at=run.created_at,
            used=False,
            hash=hashlib.sha3_256(raw).hexdigest(),
        )
        ref = WorkflowNodeExecutionOffload(
            tenant_id=TENANT_ID,
            app_id=run.app_id,
            node_execution_id=node.id,
            type_=ExecutionOffLoadType.OUTPUTS,
            file_id=upload.id,
        )
        with sessions.begin() as session:
            session.add_all([run, node, upload, ref])
        storage.save(upload.key, raw)
        return cls(run, node, upload, text)

    def assert_restored(self, sessions: sessionmaker[Session]) -> None:
        with sessions() as session:
            assert session.get(WorkflowRun, self.run.id) is not None
            stmt = select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.id == self.node.id)
            restored = session.scalars(WorkflowNodeExecutionModel.preload_offload_data(stmt)).one()
            assert [ref.file_id for ref in restored.offload_data] == [self.upload.id]
            repo = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sessions)
            assert repo.load_full_outputs(restored) == {"text": self.text}
            assert hashlib.sha3_256(storage.load(self.upload.key)).hexdigest() == self.upload.hash


@dataclass
class Archives:
    sessions: sessionmaker[Session]
    store: ArchiveStore
    maintenance: WorkflowRunBundleArchiveMaintenance

    def write(self, *items: OffloadedRun, legacy: bool = False) -> str:
        writer = WorkflowRunArchiver(start_from=datetime(2025, 3, 1), end_before=datetime(2025, 4, 1))
        with self.sessions() as session:
            result = writer._archive_bundle(session, self.store, [item.run for item in items])
            assert result.success, result.error
            prefix = result.object_prefix
            if legacy:
                # Historical V2 writers persisted the offload references alone.
                key = f"{prefix}/manifest.json"
                manifest = decode_archive_bundle_manifest(self.store.get_object(key))
                self.store.delete_object(manifest["tables"].pop(OFFLOAD_FILES_TABLE)["object_key"])
                data = json.dumps(manifest).encode()
                self.store.put_object(key, data)
                upsert_archive_bundle_index_from_manifest(session, manifest, len(data))
                session.commit()
        return prefix

    def delete_online(self, *, expected_error: str | None = None) -> None:
        result = self.maintenance.delete_batch(
            tenant_ids=[TENANT_ID], target_year=2025, target_month=3, after_catalog_id=None, limit=10
        )
        assert [bundle.error for bundle in result.results] == [expected_error]
        assert result.bundles_succeeded == int(expected_error is None)

    def restore(self, *, expected_error: str | None = None) -> None:
        result = self.maintenance.restore_batch(
            tenant_ids=[TENANT_ID], target_year=2025, target_month=3, after_catalog_id=None, limit=10
        )
        assert [bundle.error for bundle in result.results] == [expected_error]
        assert result.bundles_succeeded == int(expected_error is None)


@pytest.fixture
def archives(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Archives:
    # The maintenance CLIs resolve db.engine and file storage at invocation time.
    monkeypatch.setattr(type(db), "engine", property(lambda _: sqlite_engine))
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage("fs", root=str(tmp_path)), raising=False)
    store = ArchiveStore()
    monkeypatch.setattr(bundle_archive_maintenance, "get_archive_storage", lambda: store)
    return Archives(
        sqlite_session_factory,
        store,
        WorkflowRunBundleArchiveMaintenance(storage=store, session_factory=sqlite_session_factory),
    )


def _clean_orphans() -> None:
    clear_orphaned_file_records.main(["--force"], standalone_mode=False)
    remove_orphaned_files_on_storage.main(["--force", "--writers-stopped"], standalone_mode=False)


@pytest.mark.parametrize("legacy", [False, True])
def test_full_output_survives_both_orphan_cleanups(archives: Archives, legacy: bool) -> None:
    output = OffloadedRun.create(archives.sessions, "归档输出" * 25_000)
    archives.write(output, legacy=legacy)
    archives.delete_online()
    _clean_orphans()

    with archives.sessions() as session:
        assert session.get(WorkflowRun, output.run.id) is None
        assert session.get(WorkflowNodeExecutionModel, output.node.id) is None
        assert session.get(UploadFile, output.upload.id) is None
    assert not storage.exists(output.upload.key)

    archives.restore()
    output.assert_restored(archives.sessions)


def test_cleanup_preserves_last_live_copy_when_archived_file_is_lost(archives: Archives) -> None:
    output = OffloadedRun.create(archives.sessions, "last remaining copy")
    prefix = archives.write(output)
    archives.delete_online()
    key = f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet"
    archives.store.delete_object(key)

    with pytest.raises(click.ClickException, match=OFFLOAD_FILES_TABLE):
        clear_orphaned_file_records.main(["--force"], standalone_mode=False)
    with archives.sessions.begin() as session:
        upload = session.get(UploadFile, output.upload.id)
        assert upload is not None
        session.delete(upload)  # Older cleanup may already have removed the metadata.
    with pytest.raises(FileNotFoundError, match=OFFLOAD_FILES_TABLE):
        remove_orphaned_files_on_storage.main(["--force", "--writers-stopped"], standalone_mode=False)
    assert hashlib.sha3_256(storage.load(output.upload.key)).hexdigest() == output.upload.hash


def test_restore_repairs_missing_file_while_node_is_still_live(archives: Archives) -> None:
    """A retry with live node references must recover the original output from the archive."""
    output = OffloadedRun.create(archives.sessions, "missing live file")
    archives.write(output)
    storage.delete(output.upload.key)

    archives.restore()
    output.assert_restored(archives.sessions)
    archives.restore()
    output.assert_restored(archives.sessions)


def test_restore_preserves_conflicting_live_content(archives: Archives) -> None:
    """A conflicting object must survive a failed restore without resurrecting the deleted run."""
    output = OffloadedRun.create(archives.sessions, "archived")
    archives.write(output)
    archives.delete_online()
    _clean_orphans()
    storage.save(output.upload.key, b'{"text":"new live value"}')

    archives.restore(expected_error=f"Live offload file content differs from archive for {output.upload.id}")

    assert storage.load(output.upload.key) == b'{"text":"new live value"}'
    with archives.sessions() as session:
        assert session.get(UploadFile, output.upload.id) is None
        assert session.get(WorkflowRun, output.run.id) is None


def test_cleanup_keeps_unmapped_legacy_json_only_for_affected_tenant(archives: Archives) -> None:
    """When upload metadata is lost, cleanup must preserve the tenant's last possible copy."""
    output = OffloadedRun.create(archives.sessions, "legacy output")
    archives.write(output, legacy=True)
    with archives.sessions.begin() as session:
        upload = session.get(UploadFile, output.upload.id)
        assert upload is not None
        session.delete(upload)
    other_key = f"upload_files/{uuid4()}/{uuid4()}.json"
    storage.save(other_key, b"{}")

    with pytest.raises(click.ClickException, match="Retained 1 objects"):
        remove_orphaned_files_on_storage.main(["--force", "--writers-stopped"], standalone_mode=False)

    assert hashlib.sha3_256(storage.load(output.upload.key)).hexdigest() == output.upload.hash
    assert not storage.exists(other_key)


@pytest.mark.parametrize(("replacement", "mismatch"), [(b"modified", "SHA3-256"), (b"short", "size")])
def test_legacy_delete_requires_original_offload_bytes(archives: Archives, replacement: bytes, mismatch: str) -> None:
    """Changed or truncated source data must fail validation before live rows can be deleted."""
    output = OffloadedRun.create(archives.sessions, "original")
    archives.write(output, legacy=True)
    replaced = storage.load(output.upload.key).replace(b"original", replacement)
    storage.save(output.upload.key, replaced)

    archives.delete_online(expected_error=f"Archived content {mismatch} mismatch for upload {output.upload.id}")
    with archives.sessions() as session:
        assert session.get(WorkflowRun, output.run.id) is not None
        assert session.get(WorkflowNodeExecutionModel, output.node.id) is not None
    assert storage.load(output.upload.key) == replaced


def test_rebuilt_catalog_counts_legacy_supplement_once(archives: Archives) -> None:
    """Rebuild a lost catalog and retry it, preserving both manifest size and the supplemental payload size."""
    output = OffloadedRun.create(archives.sessions, "supplement")
    prefix = archives.write(output, legacy=True)
    archives.delete_online()
    supplement_size = len(archives.store.get_object(f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet"))
    with archives.sessions.begin() as session:
        bundle = session.scalars(select(WorkflowRunArchiveBundle)).one()
        manifest_archive_size = bundle.archive_bytes
        assert bundle.supplement_bytes == supplement_size
        session.delete(bundle)

    backfill = WorkflowRunArchiveBundleIndexBackfill(storage=archives.store, session_factory=archives.sessions)
    repository = WorkflowRunArchiveBundleQueryRepository(session_factory=archives.sessions)
    for _ in range(2):
        summary = backfill.run(tenant_ids=[TENANT_ID], year=2025, month=3)
        assert summary.bundles_upserted == 1
        assert summary.archive_bytes == manifest_archive_size + supplement_size
        (listed,) = repository.list_for_tenant(TENANT_ID)
        assert listed.archive_bytes == summary.archive_bytes


def test_preview_does_not_publish_legacy_supplement_or_recreate_live_data(archives: Archives) -> None:
    """Both previews must validate recoverability without mutating storage or the catalog."""
    output = OffloadedRun.create(archives.sessions, "preview")
    archives.write(output, legacy=True)
    original = archives.store.objects.copy()
    archives.maintenance.dry_run = True
    archives.delete_online()
    archives.restore()
    assert archives.store.objects == original
    output.assert_restored(archives.sessions)
    with archives.sessions() as session:
        assert session.scalars(select(WorkflowRunArchiveBundle.supplement_bytes)).one() == 0

    archives.maintenance.dry_run = False
    archives.delete_online()
    _clean_orphans()
    deleted = archives.store.objects.copy()
    archives.maintenance.dry_run = True
    archives.restore()
    assert archives.store.objects == deleted
    assert not storage.exists(output.upload.key)
    with archives.sessions() as session:
        assert session.get(WorkflowRun, output.run.id) is None
        assert session.get(UploadFile, output.upload.id) is None


@pytest.mark.parametrize("missing", ["metadata", "object"])
def test_legacy_restore_requires_both_live_metadata_and_bytes(archives: Archives, missing: str) -> None:
    """A reference-only bundle reports the specific lost component when its live copy is incomplete."""
    output = OffloadedRun.create(archives.sessions, "only live copy")
    archives.write(output, legacy=True)
    if missing == "metadata":
        with archives.sessions.begin() as session:
            upload = session.get(UploadFile, output.upload.id)
            assert upload is not None
            session.delete(upload)
        error = f"Missing workflow node offload uploads: {[output.upload.id]}"
    else:
        storage.delete(output.upload.key)
        error = f"Missing workflow node offload {output.upload.id} at {output.upload.key}"

    archives.restore(expected_error=error)


@pytest.mark.parametrize("extra_bytes", [False, True], ids=["truncated", "oversized"])
def test_delete_rejects_corrupt_offload_parquet(archives: Archives, extra_bytes: bool) -> None:
    """A size mismatch in the archived payload must leave the live node and its output readable."""
    output = OffloadedRun.create(archives.sessions, "intact")
    prefix = archives.write(output)
    key = f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet"
    data = archives.store.get_object(key)
    archives.store.put_object(key, data + b"!" if extra_bytes else data[:-1])

    archives.delete_online(expected_error=f"archive object size mismatch for {key}")
    output.assert_restored(archives.sessions)


def test_multiple_offload_row_groups_restore_all_outputs(archives: Archives, monkeypatch: pytest.MonkeyPatch) -> None:
    """Files that do not fit in one row group must both survive deletion and restore."""
    monkeypatch.setattr(offload_archive, "_ROW_GROUP_BYTES", 32)
    first = OffloadedRun.create(archives.sessions, "a" * 32)
    second = OffloadedRun.create(archives.sessions, "b" * 32)
    archives.write(first, second)
    archives.delete_online()
    _clean_orphans()
    archives.restore()
    first.assert_restored(archives.sessions)
    second.assert_restored(archives.sessions)


def test_delete_preserves_changed_live_file_without_upload_hash(archives: Archives) -> None:
    """For an upload without a stored hash, deletion must compare the live bytes with the archive."""
    output = OffloadedRun.create(archives.sessions, "archived")
    with archives.sessions.begin() as session:
        upload = session.get(UploadFile, output.upload.id)
        assert upload is not None
        upload.hash = None
    archives.write(output)
    storage.save(output.upload.key, b'{"text":"changed"}')

    archives.delete_online(expected_error=f"Live offload file content differs from archive for {output.upload.id}")
    with archives.sessions() as session:
        assert session.get(WorkflowNodeExecutionModel, output.node.id) is not None
    assert storage.load(output.upload.key) == b'{"text":"changed"}'


@pytest.mark.parametrize("wrong_key", [True, False], ids=["other-bundle", "wrong-file-count"])
def test_restore_rejects_legacy_supplement_for_different_bundle(archives: Archives, wrong_key: bool) -> None:
    """A stale supplement descriptor must fail validation before any deleted rows are restored."""
    output = OffloadedRun.create(archives.sessions, "legacy supplement")
    prefix = archives.write(output, legacy=True)
    archives.delete_online()
    _clean_orphans()
    marker = f"{prefix}/{OFFLOAD_FILES_TABLE}.json"
    entry = json.loads(archives.store.get_object(marker))
    if wrong_key:
        entry["object_key"] = f"other-bundle/{OFFLOAD_FILES_TABLE}.parquet"
        error = f"Invalid offload supplement key for {prefix}"
    else:
        entry["row_count"] += 1
        error = "Offload archive entry does not match the bundle"
    archives.store.put_object(marker, json.dumps(entry).encode())

    archives.restore(expected_error=error)
    assert not storage.exists(output.upload.key)
    with archives.sessions() as session:
        assert session.get(WorkflowRun, output.run.id) is None
        assert session.get(UploadFile, output.upload.id) is None

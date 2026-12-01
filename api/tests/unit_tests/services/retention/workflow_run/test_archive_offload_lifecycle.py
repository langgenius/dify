import csv
import hashlib
import io
import json
from collections.abc import Generator
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import override
from unittest.mock import create_autospec
from uuid import uuid4
from zipfile import ZipFile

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
from libs.archive_storage import ArchiveStorageError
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
from services.retention.workflow_run import bundle_archive_maintenance
from services.retention.workflow_run.archive_app_purge import purge_app_archives
from services.retention.workflow_run.archive_bundle_index import (
    WorkflowRunArchiveBundleIndexBackfill,
    decode_archive_bundle_manifest,
    upsert_archive_bundle_index_from_manifest,
)
from services.retention.workflow_run.archive_download_preparation import (
    WorkflowRunArchiveDownloadPreparer,
    build_archive_download_month_prefix,
)
from services.retention.workflow_run.archive_download_task import (
    WorkflowRunArchiveDownloadStatus,
    WorkflowRunArchiveDownloadTask,
)
from services.retention.workflow_run.archive_download_task_cache import WorkflowRunArchiveDownloadTaskCache
from services.retention.workflow_run.archive_month_lock import WorkflowRunArchiveMonthLease
from services.retention.workflow_run.archive_paid_plan_workflow_run import WorkflowRunArchiver
from services.retention.workflow_run.bundle_archive_maintenance import WorkflowRunBundleArchiveMaintenance
from services.retention.workflow_run.constants import OFFLOAD_FILES_TABLE
from tests.unit_tests.services.retention.workflow_run.test_archive_deletion import MemoryStorage
from tests.unit_tests.services.retention.workflow_run.test_archive_download_preparation import (
    TENANT_ID,
    FakeTaskCache,
    _task,
)
from tests.unit_tests.services.retention.workflow_run.test_archive_paid_plan_workflow_run import _run


class ArchiveStore(MemoryStorage):
    """Expose the checksums and conditional reads/writes used to verify archived files."""

    @override
    def object_exists(self, key: str) -> bool:
        return key in self.objects

    @override
    def get_object_etag(self, key: str) -> str:
        return f'"{self.compute_checksum(self.get_object(key))}"'

    @override
    def put_object(self, key: str, data: bytes, *, if_match: str | None = None) -> str:
        if if_match is not None:
            assert self.get_object_etag(key) == if_match
        self.objects[key] = data
        return self.compute_checksum(data)

    @override
    def get_object_stream(self, key: str, *, if_match: str | None = None) -> Generator[bytes]:
        if if_match is not None:
            assert self.get_object_etag(key) == if_match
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

    def delete_online(self) -> None:
        result = self.maintenance.delete_batch(
            tenant_ids=[TENANT_ID], target_year=2025, target_month=3, after_catalog_id=None, limit=10
        )
        assert result.bundles_succeeded == 1, result.results

    def restore(self) -> None:
        result = self.maintenance.restore_batch(
            tenant_ids=[TENANT_ID], target_year=2025, target_month=3, after_catalog_id=None, limit=10
        )
        assert result.bundles_succeeded == 1, result.results

    def download(self, exports: MemoryStorage, lease: WorkflowRunArchiveMonthLease) -> WorkflowRunArchiveDownloadTask:
        bundles = WorkflowRunArchiveBundleQueryRepository(session_factory=self.sessions)
        records = bundles.list_for_tenant_month(TENANT_ID, year=2025, month=3)
        task = _task([(r.shard, r.bundle_id) for r in records])
        worker = WorkflowRunArchiveDownloadPreparer(
            archive_storage_provider=lambda: self.store,
            download_storage_provider=lambda: exports,
            bundles=bundles,
            cache=FakeTaskCache(task),
            month_lock=lambda **_: nullcontext(lease),
        )
        assert task.celery_task_id is not None
        result = worker.prepare(tenant_id=TENANT_ID, download_id=task.download_id, celery_task_id=task.celery_task_id)
        assert result is not None
        return result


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


def test_full_output_survives_both_orphan_cleanups(archives: Archives) -> None:
    output = OffloadedRun.create(archives.sessions, "归档输出" * 25_000)
    archives.write(output)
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


def test_mixed_app_purge_resumes_and_restores_only_survivor(
    archives: Archives, month_lease: WorkflowRunArchiveMonthLease
) -> None:
    removed = OffloadedRun.create(archives.sessions, "removed")
    survivor = OffloadedRun.create(archives.sessions, "retained")
    prefix = archives.write(removed, survivor)
    archives.delete_online()
    _clean_orphans()
    exports = MemoryStorage()
    zip_key = build_archive_download_month_prefix(tenant_id=TENANT_ID, year=2025, month=3) + "download/execution.zip"
    exports.put_object(zip_key, b"cached download containing both apps")
    cache = create_autospec(WorkflowRunArchiveDownloadTaskCache, instance=True)
    purge = partial(
        purge_app_archives,
        TENANT_ID,
        removed.run.app_id,
        sessions=archives.sessions,
        storage=archives.store,
        cache=cache,
        month_lock=lambda **_: nullcontext(month_lease),
    )
    exports.fail_key = zip_key

    with pytest.raises(ArchiveStorageError, match="storage unavailable"):
        purge(download_storage=lambda: exports)
    with archives.sessions() as session:
        source = session.scalars(
            select(WorkflowRunArchiveBundle).where(WorkflowRunArchiveBundle.purging_app_id == removed.run.app_id)
        ).one()
        assert source.app_purge_prepared
    assert exports.get_object(zip_key)
    exports.fail_key = None
    purge(download_storage=lambda: exports)
    assert exports.list_objects("") == []
    cache.delete.assert_called_with(tenant_id=TENANT_ID, download_id="download")
    assert archives.store.list_objects(prefix + "/") == []
    archives.restore()
    survivor.assert_restored(archives.sessions)
    with archives.sessions() as session:
        assert session.get(WorkflowRun, removed.run.id) is None
        assert session.get(UploadFile, removed.upload.id) is None
    assert not storage.exists(removed.upload.key)


def test_partial_legacy_download_keeps_sibling_and_names_missing_file(
    archives: Archives, month_lease: WorkflowRunArchiveMonthLease
) -> None:
    lost = OffloadedRun.create(archives.sessions, "lost")
    survivor = OffloadedRun.create(archives.sessions, "retained")
    prefix = archives.write(lost, survivor, legacy=True)
    with archives.sessions.begin() as session:
        session.delete(lost.upload)
    storage.delete(lost.upload.key)
    exports = MemoryStorage()

    task = archives.download(exports, month_lease)
    assert task.status == WorkflowRunArchiveDownloadStatus.READY, task.error
    assert task.missing_offload_count == 1
    assert task.file_name
    assert task.file_name.endswith("-partial.zip")
    assert task.storage_key
    root = "workflow-run-logs-2025-03"
    with ZipFile(io.BytesIO(exports.get_object(task.storage_key))) as archive:
        assert json.loads(archive.read(f"{root}/missing_offload_files.json")) == [
            {"workflow_run_id": lost.run.id, "node_execution_id": lost.node.id, "file_id": lost.upload.id}
        ]
        runs = csv.DictReader(io.StringIO(archive.read(f"{root}/workflow_runs.csv").decode()))
        assert {row["id"] for row in runs} == {lost.run.id, survivor.run.id}
        files = csv.DictReader(io.StringIO(archive.read(f"{root}/{OFFLOAD_FILES_TABLE}.csv").decode()))
        assert [(row["id"], json.loads(row["content"])) for row in files] == [
            (survivor.upload.id, {"text": survivor.text})
        ]
    assert not archives.store.object_exists(f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet")
    assert not archives.store.object_exists(f"{prefix}/{OFFLOAD_FILES_TABLE}.json")


def test_legacy_download_rejects_same_size_corruption(
    archives: Archives, month_lease: WorkflowRunArchiveMonthLease
) -> None:
    output = OffloadedRun.create(archives.sessions, "original")
    archives.write(output, legacy=True)
    storage.save(output.upload.key, storage.load(output.upload.key).replace(b"original", b"tampered"))
    exports = MemoryStorage()

    task = archives.download(exports, month_lease)
    assert task.status == WorkflowRunArchiveDownloadStatus.FAILED
    assert task.error
    assert "SHA3-256" in task.error
    assert output.upload.id in task.error
    assert task.storage_key is None
    assert exports.list_objects("") == []


def test_repeated_download_and_backfill_count_supplement_once(
    archives: Archives, month_lease: WorkflowRunArchiveMonthLease
) -> None:
    output = OffloadedRun.create(archives.sessions, "legacy output")
    prefix = archives.write(output, legacy=True)
    query = WorkflowRunArchiveBundleQueryRepository(session_factory=archives.sessions)
    (original,) = query.list_for_tenant(TENANT_ID)
    exports = MemoryStorage()
    for _ in range(2):
        task = archives.download(exports, month_lease)
        assert task.status == WorkflowRunArchiveDownloadStatus.READY, task.error
        assert task.missing_offload_count == 0
        extra = len(archives.store.get_object(f"{prefix}/{OFFLOAD_FILES_TABLE}.parquet"))
        assert query.list_for_tenant(TENANT_ID)[0].archive_bytes == original.archive_bytes + extra

    with archives.sessions.begin() as session:
        row = session.get(WorkflowRunArchiveBundle, original.catalog_id)
        assert row is not None
        row.supplement_bytes = 0  # Catalog predates supplement accounting.
    backfill = WorkflowRunArchiveBundleIndexBackfill(session_factory=archives.sessions, storage=archives.store)
    for _ in range(2):
        summary = backfill.run(tenant_ids=[TENANT_ID])
        assert summary.bundles_upserted == 1
        assert not summary.errors
        assert query.list_for_tenant(TENANT_ID)[0].archive_bytes == original.archive_bytes + extra

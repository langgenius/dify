import hashlib
import json
from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import override
from unittest.mock import Mock
from uuid import uuid4

import pyarrow.parquet as pq
import pytest
from botocore.exceptions import ClientError
from sqlalchemy import Engine, delete, event, select
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.dml import Insert

from commands.retention import backfill_workflow_run_offload_files
from commands.storage import clear_orphaned_file_records, remove_orphaned_files_on_storage
from configs import dify_config
from core.repositories.sqlalchemy_workflow_node_execution_repository import SQLAlchemyWorkflowNodeExecutionRepository
from extensions.ext_database import db
from extensions.ext_storage import storage
from extensions.storage.aws_s3_storage import AwsS3Storage
from extensions.storage.opendal_storage import OpenDALStorage
from extensions.storage.storage_type import StorageType
from graphon.entities import WorkflowNodeExecution
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from models.enums import CreatorUserRole, EndUserType, ExecutionOffLoadType
from models.model import EndUser, UploadFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowRunArchiveBundle,
)
from repositories.file.upload_file_repository import get_archive_uploads
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from services.file_adapters import build_file_service
from services.retention.workflow_run.archive_bundle_index import (
    decode_archive_bundle_manifest,
    upsert_archive_bundle_index_from_manifest,
)
from services.retention.workflow_run.archive_paid_plan_workflow_run import WorkflowRunArchiver
from services.retention.workflow_run.archive_parquet import OFFLOAD_FILES_TABLE
from services.retention.workflow_run.bundle_archive_maintenance import WorkflowRunBundleArchiveMaintenance
from tests.helpers.unit.model_factories import make_account
from tests.unit_tests.services.retention.workflow_run.test_archive_deletion import MemoryStorage
from tests.unit_tests.services.retention.workflow_run.test_archive_paid_plan_workflow_run import _run

OUTPUT = {"text": "归档输出" * 25_000}


class ArchiveStore(MemoryStorage):
    @override
    def object_exists(self, key: str) -> bool:
        return key in self.objects

    @override
    def get_object_stream(self, key: str) -> Generator[bytes]:
        yield self.get_object(key)


@dataclass
class Bundle:
    sessions: sessionmaker[Session]
    store: ArchiveStore
    prefix: str
    run: WorkflowRun
    node_id: str
    upload: UploadFile

    def convert_to_legacy(self) -> None:
        key = f"{self.prefix}/manifest.json"
        manifest = decode_archive_bundle_manifest(self.store.get_object(key))
        self.store.delete_object(manifest["tables"].pop(OFFLOAD_FILES_TABLE)["object_key"])
        data = json.dumps(manifest).encode()
        self.store.put_object(key, data)
        with self.sessions.begin() as session:
            upsert_archive_bundle_index_from_manifest(session, manifest, len(data))

    def maintain(self, *, restore: bool = False, expected_error: str | None = None) -> None:
        maintenance = WorkflowRunBundleArchiveMaintenance(storage=self.store, session_factory=self.sessions)
        operation = maintenance.restore_batch if restore else maintenance.delete_batch
        summary = operation(
            tenant_ids=[self.run.tenant_id], target_year=2025, target_month=3, after_catalog_id=None, limit=1
        )
        assert [result.error for result in summary.results] == [expected_error]
        assert summary.bundles_succeeded == int(expected_error is None)
        if expected_error is not None:
            assert summary.next_catalog_id is None

    def assert_readable(self) -> None:
        with self.sessions() as session:
            stmt = select(WorkflowNodeExecutionModel).where(WorkflowNodeExecutionModel.id == self.node_id)
            node = session.scalars(WorkflowNodeExecutionModel.preload_offload_data(stmt)).one()
            assert [ref.file_id for ref in node.offload_data] == [self.upload.id]
            assert DifyAPISQLAlchemyWorkflowNodeExecutionRepository(self.sessions).load_full_outputs(node) == OUTPUT
            key = session.get_one(UploadFile, self.upload.id).key
        assert hashlib.sha3_256(storage.load(key)).hexdigest() == self.upload.hash


@pytest.fixture
def bundle(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Bundle:
    sessions = sqlite_session_factory
    monkeypatch.setattr(type(db), "engine", property(lambda _: sqlite_engine))
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage("fs", root=str(tmp_path)), raising=False)
    monkeypatch.setattr(dify_config, "WORKFLOW_VARIABLE_TRUNCATION_STRING_LENGTH", 100)
    monkeypatch.setattr(dify_config, "WORKFLOW_VARIABLE_TRUNCATION_MAX_SIZE", 1000)
    run = _run(str(uuid4()))
    run.tenant_id, run.app_id, run.workflow_id, run.created_by = (str(uuid4()) for _ in range(4))
    with sessions.begin() as session:
        session.add(run)
    node = WorkflowNodeExecution(
        id=str(uuid4()),
        workflow_id=run.workflow_id,
        workflow_execution_id=run.id,
        node_id="llm",
        node_type=BuiltinNodeTypes.LLM,
        title="LLM",
        index=1,
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        inputs=OUTPUT if getattr(request, "param", None) == "two_offloads" else None,
        outputs=OUTPUT,
        created_at=run.created_at,
    )
    repo = SQLAlchemyWorkflowNodeExecutionRepository(
        sessions,
        run.tenant_id,
        make_account(account_id=run.created_by),
        run.app_id,
        WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        build_file_service(session_factory=sessions),
    )
    repo.save_with_execution_data(node)

    archive = ArchiveStore()
    writer = WorkflowRunArchiver(start_from=datetime(2025, 3, 1), end_before=datetime(2025, 4, 1))
    with sessions() as session:
        upload = session.scalars(
            select(UploadFile)
            .join(WorkflowNodeExecutionOffload, WorkflowNodeExecutionOffload.file_id == UploadFile.id)
            .where(WorkflowNodeExecutionOffload.type_ == ExecutionOffLoadType.OUTPUTS)
        ).one()
        if getattr(request, "param", None) == "guest":
            session.add(
                EndUser(
                    id=upload.created_by,
                    tenant_id=run.tenant_id,
                    app_id=run.app_id,
                    type=EndUserType.BROWSER,
                    session_id=str(uuid4()),
                )
            )
            upload.created_by_role = CreatorUserRole.END_USER
            session.commit()
        result = writer._archive_bundle(session, archive, [run])
        assert result.success, result.error
    return Bundle(sessions, archive, result.object_prefix, run, node.id, upload)


def clean_orphans() -> None:
    clear_orphaned_file_records.main(["--force"], standalone_mode=False)
    remove_orphaned_files_on_storage.main(["--force", "--writers-stopped"], standalone_mode=False)


def test_restore_after_both_orphan_cleanups(bundle: Bundle) -> None:
    bundle.maintain()
    clean_orphans()
    with bundle.sessions() as session:
        assert session.get(WorkflowNodeExecutionModel, bundle.node_id) is None
        assert session.get(UploadFile, bundle.upload.id) is None
    assert not storage.exists(bundle.upload.key)
    bundle.maintain(restore=True)
    bundle.assert_readable()
    bundle.maintain(restore=True)
    bundle.assert_readable()


def test_legacy_delete_preserves_only_live_copy(bundle: Bundle) -> None:
    bundle.convert_to_legacy()
    bundle_id = bundle.prefix.rsplit("bundle=", 1)[1]
    with bundle.sessions() as session:
        catalog_id = session.scalars(select(WorkflowRunArchiveBundle.id)).one()
    bundle.maintain(
        expected_error=f"Cannot delete live offload references for legacy bundle {bundle_id}. "
        f"Run backfill-workflow-run-offload-files --catalog-id {catalog_id}"
    )
    clean_orphans()
    bundle.assert_readable()
    storage.delete(bundle.upload.key)
    bundle.maintain(
        restore=True, expected_error=f"Missing workflow node offload {bundle.upload.id} at {bundle.upload.key}"
    )


def test_deleted_legacy_bundle_can_use_surviving_upload(bundle: Bundle) -> None:
    bundle.maintain()
    bundle.convert_to_legacy()
    bundle.maintain(restore=True)
    bundle.assert_readable()


def test_corrupt_archive_preserves_online_rows(bundle: Bundle) -> None:
    key = f"{bundle.prefix}/{OFFLOAD_FILES_TABLE}.parquet"
    bundle.store.put_object(key, b"truncated")
    bundle.maintain(expected_error=f"archive object size mismatch for {key}")
    bundle.assert_readable()


def test_restore_conflict_can_be_retried(bundle: Bundle) -> None:
    original = storage.load(bundle.upload.key)
    bundle.maintain()
    storage.save(bundle.upload.key, b"conflict")
    bundle.maintain(
        restore=True, expected_error=f"Live offload file content differs from archive for {bundle.upload.id}"
    )
    assert storage.load(bundle.upload.key) == b"conflict"
    with bundle.sessions() as session:
        assert session.get(UploadFile, bundle.upload.id) is not None
        assert session.get(WorkflowRun, bundle.run.id) is None
    storage.save(bundle.upload.key, original)
    bundle.maintain(restore=True)
    bundle.assert_readable()


def test_delete_bundle_accepts_matching_partial_rows_and_deletes_only_that_subset(bundle: Bundle) -> None:
    unrelated = _run(str(uuid4()))
    with bundle.sessions.begin() as session:
        session.add(unrelated)
        session.execute(delete(WorkflowRun).where(WorkflowRun.id == bundle.run.id))
    bundle.maintain()
    with bundle.sessions() as session:
        assert session.get(WorkflowNodeExecutionModel, bundle.node_id) is None
        assert session.scalar(select(WorkflowNodeExecutionOffload.id)) is None
        assert session.get(WorkflowRun, unrelated.id) is not None
        assert session.get(UploadFile, bundle.upload.id) is not None
    assert bundle.store.object_exists(f"{bundle.prefix}/_DELETED")


def test_delete_refuses_to_release_a_migrated_upload(bundle: Bundle) -> None:
    new_owner = str(uuid4())
    with bundle.sessions.begin() as session:
        upload = session.get_one(UploadFile, bundle.upload.id)
        upload.created_by = new_owner
    bundle.maintain(expected_error=f"Conflicting live upload for workflow node offload {bundle.upload.id}")
    clean_orphans()
    bundle.assert_readable()
    with bundle.sessions() as session:
        assert session.get_one(UploadFile, bundle.upload.id).created_by == new_owner


def test_deleted_retry_verifies_archived_files(bundle: Bundle) -> None:
    bundle.maintain()
    clean_orphans()
    bundle.maintain()
    key = f"{bundle.prefix}/{OFFLOAD_FILES_TABLE}.parquet"
    bundle.store.delete_object(key)
    bundle.maintain(expected_error=key)


@pytest.mark.parametrize("restore", [False, True])
def test_s3_read_denied_preserves_existing_blob(bundle: Bundle, monkeypatch: pytest.MonkeyPatch, restore: bool) -> None:
    if restore:
        bundle.maintain()
    client = Mock()
    error = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
    client.head_object.side_effect = ClientError({"Error": {"Code": "403"}}, "HeadObject")
    client.get_object.side_effect = error
    s3 = object.__new__(AwsS3Storage)
    s3.client, s3.bucket_name = client, "bucket"
    monkeypatch.setattr(storage, "storage_runner", s3)
    bundle.maintain(restore=restore, expected_error=str(error))
    client.head_object.assert_not_called()
    client.get_object.assert_called_once()
    client.put_object.assert_not_called()


def test_unconfirmed_write_does_not_restore_references(bundle: Bundle, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle.maintain()
    clean_orphans()
    monkeypatch.setattr(storage.storage_runner, "save", Mock(return_value=None))
    bundle.maintain(restore=True, expected_error="File not found")
    with bundle.sessions() as session:
        assert session.get(UploadFile, bundle.upload.id) is None
        assert session.get(WorkflowRun, bundle.run.id) is None
    assert bundle.store.object_exists(f"{bundle.prefix}/_DELETED")


@pytest.mark.parametrize("bundle", ["two_offloads"], indirect=True)
def test_later_conflict_leaves_first_blob_absent(bundle: Bundle) -> None:
    key = f"{bundle.prefix}/{OFFLOAD_FILES_TABLE}.parquet"
    first, second = pq.read_table(BytesIO(bundle.store.get_object(key)), columns=["id", "key"]).to_pylist()
    bundle.maintain()
    with bundle.sessions.begin() as session:
        session.execute(delete(UploadFile).where(UploadFile.id == first["id"]))
    storage.delete(first["key"])
    storage.save(second["key"], b"conflict")
    bundle.maintain(restore=True, expected_error=f"Live offload file content differs from archive for {second['id']}")
    assert not storage.exists(first["key"])
    assert storage.load(second["key"]) == b"conflict"
    with bundle.sessions() as session:
        assert session.get(UploadFile, first["id"]) is None


def test_mysql_restore_compiles_only_missing_inserts(
    bundle: Bundle, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    inserts = []

    def compile_insert(_conn, clause, _multiparams, _params, _execution_options):
        if isinstance(clause, Insert):
            clause.compile(dialect=mysql.dialect())
            inserts.append(clause.table.name)

    monkeypatch.setattr(sqlite_engine.dialect, "name", "mysql")
    event.listen(sqlite_engine, "before_execute", compile_insert)
    try:
        bundle.maintain(restore=True)
        assert not inserts
        bundle.maintain()
        clean_orphans()
        bundle.maintain(restore=True)
        assert {"upload_files", "workflow_runs", "workflow_node_execution_offload"} <= set(inserts)
        bundle.assert_readable()
    finally:
        event.remove(sqlite_engine, "before_execute", compile_insert)


def test_live_restore_rechecks_catalog_after_repair(bundle: Bundle, sqlite_engine: Engine) -> None:
    bundle.store.put_object(f"{bundle.prefix}/_RESTORE_STARTED", b"")
    storage.delete(bundle.upload.key)

    def finish_permanent_deletion(_session: Session) -> None:
        with sqlite_engine.begin() as conn:
            conn.execute(delete(WorkflowRunArchiveBundle))
        bundle.store.objects.clear()

    event.listen(bundle.sessions, "after_commit", finish_permanent_deletion, once=True)
    bundle.maintain(restore=True, expected_error="archive catalog row disappeared before bundle maintenance")
    assert not bundle.store.objects


def test_upgraded_legacy_bundle_survives_cleanup(bundle: Bundle, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle.convert_to_legacy()
    with bundle.sessions() as session:
        catalog_id = session.scalars(select(WorkflowRunArchiveBundle.id)).one()
    maintenance = WorkflowRunBundleArchiveMaintenance(storage=bundle.store, session_factory=bundle.sessions)
    original = storage.load(bundle.upload.key)
    storage.delete(bundle.upload.key)
    with pytest.raises(FileNotFoundError):
        maintenance.backfill_offload_files(catalog_id)
    manifest_key = f"{bundle.prefix}/manifest.json"
    assert OFFLOAD_FILES_TABLE not in decode_archive_bundle_manifest(bundle.store.get_object(manifest_key))["tables"]
    storage.save(bundle.upload.key, original)
    monkeypatch.setattr(WorkflowRunBundleArchiveMaintenance, "_get_archive_storage", staticmethod(lambda: bundle.store))
    backfill_workflow_run_offload_files.main(["--catalog-id", catalog_id], standalone_mode=False)
    # Simulate interruption after manifest publication but before the index transaction committed.
    with bundle.sessions.begin() as session:
        session.get_one(WorkflowRunArchiveBundle, catalog_id).archive_bytes = 0
    maintenance.backfill_offload_files(catalog_id)
    bundle.maintain()
    clean_orphans()
    bundle.maintain(restore=True)
    bundle.assert_readable()


@pytest.mark.parametrize("bundle", ["guest"], indirect=True)
def test_unknown_guest_owner_is_not_resurrected(bundle: Bundle) -> None:
    bundle.maintain()
    with bundle.sessions.begin() as session:
        session.get_one(UploadFile, bundle.upload.id).created_by = str(uuid4())
    clean_orphans()
    bundle.maintain(
        restore=True, expected_error=f"Cannot establish current ownership of reclaimed upload {bundle.upload.id}"
    )
    with bundle.sessions() as session:
        assert session.get(UploadFile, bundle.upload.id) is None


def test_late_reclamation_cannot_delete_restored_blob(bundle: Bundle, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle.maintain()
    with bundle.sessions.begin() as session:
        session.execute(delete(UploadFile).where(UploadFile.id == bundle.upload.id))
    monkeypatch.setattr(dify_config, "STORAGE_TYPE", StorageType.S3)
    bundle.maintain(restore=True)
    with bundle.sessions() as session:
        restored = session.get_one(UploadFile, bundle.upload.id)
        assert restored.key != bundle.upload.key
        assert restored.storage_type == StorageType.S3
    storage.delete(bundle.upload.key)
    bundle.assert_readable()
    bundle.maintain()
    bundle.maintain(restore=True)
    bundle.assert_readable()


@pytest.mark.parametrize("bundle", ["two_offloads"], indirect=True)
@pytest.mark.parametrize("fault", ["second-write", "restore-rows"])
def test_failed_restore_removes_its_blobs(bundle: Bundle, fault: str, monkeypatch: pytest.MonkeyPatch) -> None:
    bundle.maintain()
    clean_orphans()
    save = storage.save
    keys = []

    def write(key: str, content: bytes) -> None:
        keys.append(key)
        save(key, content)
        if fault == "second-write" and len(keys) == 2:
            raise RuntimeError(fault)

    monkeypatch.setattr(storage, "save", write)
    if fault == "restore-rows":
        monkeypatch.setattr(
            WorkflowRunBundleArchiveMaintenance, "_restore_bundle_rows", Mock(side_effect=RuntimeError(fault))
        )
    bundle.maintain(restore=True, expected_error=fault)
    assert len(keys) == 2
    assert not any(storage.exists(key) for key in keys)


def test_upload_lookup_batches_ids_in_lock_order(bundle: Bundle, sqlite_engine: Engine) -> None:
    ids = {str(uuid4()) for _ in range(1000)} | {bundle.upload.id}
    batches = []

    def record(_conn, _cursor, statement, parameters, _context, _many):
        if "FROM upload_files" in statement:
            batches.append(list(parameters))

    event.listen(sqlite_engine, "before_cursor_execute", record)
    try:
        with bundle.sessions() as session:
            assert get_archive_uploads(session, ids, lock=True).keys() == {bundle.upload.id}
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", record)
    assert [len(batch) for batch in batches] == [500, 500, 1]
    assert [value for batch in batches for value in batch] == sorted(ids)

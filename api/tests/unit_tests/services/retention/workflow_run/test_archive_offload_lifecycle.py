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
)
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from services.retention.workflow_run import bundle_archive_maintenance
from services.retention.workflow_run.archive_bundle_index import (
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

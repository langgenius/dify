"""Offloaded node payloads must survive the archive, delete, orphan cleanup and restore cycle."""

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import override

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from commands.storage import _delete_orphaned_upload_files, _find_orphaned_upload_files
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.enums import BuiltinNodeTypes, WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from libs.archive_storage import ArchiveStorage
from models.enums import CreatorUserRole, ExecutionOffLoadType, WorkflowRunTriggeredFrom
from models.model import UploadFile
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from services.retention.workflow_run.archive_paid_plan_workflow_run import WorkflowRunArchiver
from services.retention.workflow_run.bundle_archive_maintenance import (
    BundleOperationSummary,
    WorkflowRunBundleArchiveMaintenance,
)
from tests.helpers.unit.model_factories import make_upload_file

TENANT_ID = "1251fe32-c0c7-4fe2-a7bd-a8105267faf5"
RUN_ID = "2251fe32-c0c7-4fe2-a7bd-a8105267faf5"
NODE_EXECUTION_ID = "3251fe32-c0c7-4fe2-a7bd-a8105267faf5"
FILE_ID = "4251fe32-c0c7-4fe2-a7bd-a8105267faf5"
FILE_KEY = f"upload_files/{TENANT_ID}/node-output.json"
FULL_OUTPUTS = {"text": "x" * 100_000}
CREATED_AT = datetime(2025, 3, 15, 10)


class _MemoryArchive(ArchiveStorage):
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    @override
    def object_exists(self, key: str) -> bool:
        return key in self.objects

    @override
    def get_object(self, key: str) -> bytes:
        try:
            return self.objects[key]
        except KeyError as error:
            raise FileNotFoundError(key) from error

    @override
    def put_object(self, key: str, data: bytes) -> str:
        self.objects[key] = data
        return ""

    @override
    def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)

    @override
    def list_objects(self, prefix: str) -> list[str]:
        return sorted(key for key in self.objects if key.startswith(prefix))

    def content_key(self) -> str:
        return next(key for key in self.objects if key.endswith(FILE_ID))


@pytest.fixture
def archive(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> _MemoryArchive:
    """Archive one run whose node output is offloaded; its source rows are still online."""
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    storage.save(FILE_KEY, json.dumps(FULL_OUTPUTS).encode())
    run = WorkflowRun(
        id=RUN_ID,
        tenant_id=TENANT_ID,
        app_id="app-1",
        workflow_id="workflow-1",
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="1",
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.SUCCEEDED,
        outputs="{}",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        finished_at=CREATED_AT,
    )
    run.created_at = CREATED_AT
    execution = WorkflowNodeExecutionModel(
        tenant_id=TENANT_ID,
        app_id="app-1",
        workflow_id="workflow-1",
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id=RUN_ID,
        index=1,
        node_id="code",
        node_type=BuiltinNodeTypes.CODE,
        title="Code",
        inputs="{}",
        process_data="{}",
        outputs=json.dumps({"text": "truncated"}),
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )
    execution.id = NODE_EXECUTION_ID
    offload = WorkflowNodeExecutionOffload(
        tenant_id=TENANT_ID,
        app_id="app-1",
        node_execution_id=NODE_EXECUTION_ID,
        type_=ExecutionOffLoadType.OUTPUTS,
        file_id=FILE_ID,
    )
    upload = make_upload_file(file_id=FILE_ID, tenant_id=TENANT_ID, key=FILE_KEY, name="node-output.json")
    with sqlite_session_factory.begin() as session:
        session.add_all([run, execution, offload, upload])
    archive = _MemoryArchive()
    archiver = WorkflowRunArchiver(start_from=datetime(2025, 3, 1), end_before=datetime(2025, 4, 1))
    result = archiver._archive_bundle_once(sqlite_session_factory, archive, [run])
    assert result.success, result.error
    return archive


@pytest.fixture
def maintain(
    archive: _MemoryArchive, sqlite_session_factory: sessionmaker[Session]
) -> Callable[..., BundleOperationSummary]:
    def run(operation: str, *, dry_run: bool = False) -> BundleOperationSummary:
        maintenance = WorkflowRunBundleArchiveMaintenance(
            dry_run=dry_run, storage=archive, session_factory=sqlite_session_factory
        )
        batch = maintenance.delete_batch if operation == "delete" else maintenance.restore_batch
        return batch(tenant_ids=[TENANT_ID], target_year=2025, target_month=3, after_catalog_id=None, limit=1)

    return run


def _reclaim_orphaned_files(session_factory: sessionmaker[Session]) -> None:
    """Run the record cleanup, then remove the storage object that no longer has an owner."""
    deleted_ids = _delete_orphaned_upload_files(session_factory, _find_orphaned_upload_files(session_factory))
    assert deleted_ids == (FILE_ID,)
    storage.delete(FILE_KEY)


def _load_full_outputs(session_factory: sessionmaker[Session]) -> object:
    with session_factory() as session:
        execution = session.scalars(
            WorkflowNodeExecutionModel.preload_offload_data(select(WorkflowNodeExecutionModel))
        ).one()
        return DifyAPISQLAlchemyWorkflowNodeExecutionRepository(session_factory).load_full_outputs(execution)


def _offload_count(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return len(session.scalars(select(WorkflowNodeExecutionOffload)).all())


def test_restore_recovers_offloaded_output_after_orphan_cleanup(
    maintain: Callable[..., BundleOperationSummary],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory() as session:
        original = session.get_one(UploadFile, FILE_ID)

    # The second cycle proves that a restored run can be deleted, reclaimed and restored again.
    for _cycle in range(2):
        assert maintain("delete").bundles_failed == 0
        _reclaim_orphaned_files(sqlite_session_factory)
        assert maintain("restore").bundles_failed == 0

        assert _load_full_outputs(sqlite_session_factory) == FULL_OUTPUTS
        with sqlite_session_factory() as session:
            restored = session.get_one(UploadFile, FILE_ID)
        assert (restored.key, restored.name, restored.created_by, restored.created_at) == (
            original.key,
            original.name,
            original.created_by,
            original.created_at,
        )


@pytest.mark.parametrize("reclaimed", ["nothing", "object"])
def test_restore_keeps_a_surviving_upload_record(
    maintain: Callable[..., BundleOperationSummary],
    sqlite_session_factory: sessionmaker[Session],
    reclaimed: str,
) -> None:
    assert maintain("delete").bundles_failed == 0
    if reclaimed == "object":
        storage.delete(FILE_KEY)

    assert maintain("restore").bundles_failed == 0

    assert _load_full_outputs(sqlite_session_factory) == FULL_OUTPUTS


def test_delete_keeps_source_rows_when_the_payload_cannot_be_read(
    maintain: Callable[..., BundleOperationSummary],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(_key: str) -> bytes:
        raise ConnectionError("storage unavailable")

    with monkeypatch.context() as patched:
        patched.setattr(storage.storage_runner, "load_once", fail)
        summary = maintain("delete")

    assert summary.results[0].error == "storage unavailable"
    assert _offload_count(sqlite_session_factory) == 1
    # Nothing was marked as started, so the same bundle can simply be deleted again.
    assert maintain("delete").bundles_failed == 0


def test_delete_does_not_block_on_a_payload_that_is_already_missing(
    maintain: Callable[..., BundleOperationSummary],
    sqlite_session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    storage.delete(FILE_KEY)

    assert maintain("delete").bundles_failed == 0

    assert _offload_count(sqlite_session_factory) == 0
    assert FILE_ID in caplog.text


def test_second_delete_keeps_the_archived_copy_when_the_live_payload_is_missing(
    maintain: Callable[..., BundleOperationSummary],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    assert maintain("delete").bundles_failed == 0
    assert maintain("restore").bundles_failed == 0
    storage.delete(FILE_KEY)
    with sqlite_session_factory.begin() as session:
        session.execute(delete(UploadFile))

    assert maintain("delete").bundles_failed == 0
    assert maintain("restore").bundles_failed == 0

    assert _load_full_outputs(sqlite_session_factory) == FULL_OUTPUTS


def test_restore_fails_without_changes_when_the_archived_copy_is_damaged(
    archive: _MemoryArchive,
    maintain: Callable[..., BundleOperationSummary],
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    assert maintain("delete").bundles_failed == 0
    _reclaim_orphaned_files(sqlite_session_factory)
    archive.objects[archive.content_key()] = b"damaged"

    summary = maintain("restore")

    assert "checksum mismatch" in (summary.results[0].error or "")
    assert _offload_count(sqlite_session_factory) == 0
    assert not storage.exists(FILE_KEY)


def test_dry_run_delete_writes_no_archive_objects(
    archive: _MemoryArchive, maintain: Callable[..., BundleOperationSummary]
) -> None:
    before = dict(archive.objects)

    assert maintain("delete", dry_run=True).bundles_failed == 0

    assert archive.objects == before

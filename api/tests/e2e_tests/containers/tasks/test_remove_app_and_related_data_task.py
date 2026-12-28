import logging
import uuid
from dataclasses import dataclass, field
from unittest.mock import call, patch

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from core.db.session_factory import session_factory
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from graphon.variables.segments import StringSegment
from graphon.variables.types import SegmentType
from libs.datetime_utils import naive_utc_now
from models import Tenant
from models.enums import ExecutionOffLoadType
from models.model import App, UploadFile
from models.workflow import WorkflowDraftVariable, WorkflowDraftVariableFile, WorkflowNodeExecutionOffload
from services import app_storage_cleanup_service
from tasks.remove_app_and_related_data_task import (
    _delete_draft_variable_offload_data,
    delete_draft_variables_batch,
)


@dataclass
class _CleanupStorage:
    failure: Exception | None = None
    deleted: list[str] = field(default_factory=list)

    def delete(self, key: str) -> None:
        self.deleted.append(key)
        if self.failure is not None:
            raise self.failure


@pytest.fixture(autouse=True)
def cleanup_database(db_session_with_containers: Session):
    db_session_with_containers.execute(delete(WorkflowDraftVariable))
    db_session_with_containers.execute(delete(WorkflowDraftVariableFile))
    db_session_with_containers.execute(delete(WorkflowNodeExecutionOffload))
    db_session_with_containers.execute(delete(UploadFile))
    db_session_with_containers.execute(delete(App))
    db_session_with_containers.execute(delete(Tenant))
    db_session_with_containers.commit()


def _create_tenant_and_app(db_session_with_containers: Session):
    tenant = Tenant(name=f"test_tenant_{uuid.uuid4()}")
    db_session_with_containers.add(tenant)
    db_session_with_containers.flush()

    app = App(
        tenant_id=tenant.id,
        name=f"Test App for tenant {tenant.id}",
        mode="workflow",
        enable_site=True,
        enable_api=True,
    )
    db_session_with_containers.add(app)
    db_session_with_containers.commit()

    return tenant, app


def _create_draft_variables(
    db_session_with_containers,
    *,
    app_id: str,
    count: int,
    file_id_by_index: dict[int, str] | None = None,
) -> list[WorkflowDraftVariable]:
    variables: list[WorkflowDraftVariable] = []
    file_id_by_index = file_id_by_index or {}

    for i in range(count):
        variable = WorkflowDraftVariable.new_node_variable(
            app_id=app_id,
            node_id=f"node_{i}",
            name=f"var_{i}",
            value=StringSegment(value="test_value"),
            node_execution_id=str(uuid.uuid4()),
            file_id=file_id_by_index.get(i),
        )
        db_session_with_containers.add(variable)
        variables.append(variable)

    db_session_with_containers.commit()
    return variables


def _create_offload_data(db_session_with_containers, *, tenant_id: str, app_id: str, count: int):
    upload_files: list[UploadFile] = []
    variable_files: list[WorkflowDraftVariableFile] = []

    for i in range(count):
        upload_file = UploadFile(
            tenant_id=tenant_id,
            storage_type=StorageType.LOCAL,
            key=f"test/file-{uuid.uuid4()}-{i}.json",
            name=f"file-{i}.json",
            size=1024 + i,
            extension="json",
            mime_type="application/json",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by=str(uuid.uuid4()),
            created_at=naive_utc_now(),
            used=False,
        )
        db_session_with_containers.add(upload_file)
        db_session_with_containers.flush()
        upload_files.append(upload_file)

        variable_file = WorkflowDraftVariableFile(
            tenant_id=tenant_id,
            app_id=app_id,
            user_id=str(uuid.uuid4()),
            upload_file_id=upload_file.id,
            size=1024 + i,
            length=10 + i,
            value_type=SegmentType.STRING,
        )
        db_session_with_containers.add(variable_file)
        db_session_with_containers.flush()
        variable_files.append(variable_file)

    db_session_with_containers.commit()

    return {
        "upload_files": upload_files,
        "variable_files": variable_files,
    }


def test_node_execution_offload_storage_failure_preserves_rows_for_retry(
    db_session_with_containers: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, app = _create_tenant_and_app(db_session_with_containers)
    upload = UploadFile(
        tenant_id=tenant.id,
        storage_type=StorageType.LOCAL,
        key=f"test/node-offload-{uuid.uuid4()}.json",
        name="node-offload.json",
        size=1024,
        extension="json",
        mime_type="application/json",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=str(uuid.uuid4()),
        created_at=naive_utc_now(),
        used=True,
    )
    db_session_with_containers.add(upload)
    db_session_with_containers.flush()
    offload = WorkflowNodeExecutionOffload(
        tenant_id=tenant.id,
        app_id=app.id,
        node_execution_id=None,
        type_=ExecutionOffLoadType.OUTPUTS,
        file_id=upload.id,
    )
    db_session_with_containers.add(offload)
    db_session_with_containers.commit()
    upload_id, offload_id, upload_key = upload.id, offload.id, upload.key

    failing_storage = _CleanupStorage(failure=RuntimeError("storage unavailable"))
    monkeypatch.setattr(app_storage_cleanup_service, "storage", failing_storage)
    with pytest.raises(RuntimeError, match="storage unavailable"):
        app_storage_cleanup_service.cleanup_app_storage(tenant.id, app.id)

    db_session_with_containers.expire_all()
    assert db_session_with_containers.get_one(UploadFile, upload_id).key == upload_key
    assert db_session_with_containers.get_one(WorkflowNodeExecutionOffload, offload_id).file_id == upload_id

    recovery_storage = _CleanupStorage()
    monkeypatch.setattr(app_storage_cleanup_service, "storage", recovery_storage)
    app_storage_cleanup_service.cleanup_app_storage(tenant.id, app.id)

    db_session_with_containers.expire_all()
    assert db_session_with_containers.get(UploadFile, upload_id) is None
    assert db_session_with_containers.get(WorkflowNodeExecutionOffload, offload_id) is None
    assert recovery_storage.deleted == [upload_key]


class TestDeleteDraftVariablesBatch:
    def test_delete_draft_variables_batch_success(self, db_session_with_containers: Session):
        """Test successful deletion of draft variables in batches."""
        _, app1 = _create_tenant_and_app(db_session_with_containers)
        _, app2 = _create_tenant_and_app(db_session_with_containers)

        _create_draft_variables(db_session_with_containers, app_id=app1.id, count=150)
        _create_draft_variables(db_session_with_containers, app_id=app2.id, count=100)

        result = delete_draft_variables_batch(
            app1.id, batch_size=100, session_maker=session_factory.get_session_maker()
        )

        assert result == 150
        app1_remaining_count = db_session_with_containers.scalar(
            select(func.count()).select_from(WorkflowDraftVariable).where(WorkflowDraftVariable.app_id == app1.id)
        )
        app2_remaining_count = db_session_with_containers.scalar(
            select(func.count()).select_from(WorkflowDraftVariable).where(WorkflowDraftVariable.app_id == app2.id)
        )
        assert app1_remaining_count == 0
        assert app2_remaining_count == 100

    def test_delete_draft_variables_batch_empty_result(self, db_session_with_containers: Session):
        """Test deletion when no draft variables exist for the app."""
        result = delete_draft_variables_batch(
            str(uuid.uuid4()), 1000, session_maker=session_factory.get_session_maker()
        )

        assert result == 0
        assert db_session_with_containers.scalar(select(func.count()).select_from(WorkflowDraftVariable)) == 0

    @patch("tasks.remove_app_and_related_data_task._delete_draft_variable_offload_data")
    def test_delete_draft_variables_batch_logs_progress(
        self, mock_offload_cleanup, db_session_with_containers, caplog: pytest.LogCaptureFixture
    ):
        """Test that batch deletion logs progress correctly."""
        tenant, app = _create_tenant_and_app(db_session_with_containers)
        offload_data = _create_offload_data(db_session_with_containers, tenant_id=tenant.id, app_id=app.id, count=10)

        file_ids = [variable_file.id for variable_file in offload_data["variable_files"]]
        file_id_by_index: dict[int, str] = {}
        for i in range(30):
            if i % 3 == 0:
                file_id_by_index[i] = file_ids[i // 3]
        _create_draft_variables(db_session_with_containers, app_id=app.id, count=30, file_id_by_index=file_id_by_index)

        mock_offload_cleanup.return_value = len(file_id_by_index)

        with caplog.at_level(logging.INFO, logger="tasks.remove_app_and_related_data_task"):
            result = delete_draft_variables_batch(app.id, 50, session_maker=session_factory.get_session_maker())

        assert result == 30
        mock_offload_cleanup.assert_called_once()
        (called_file_ids,) = mock_offload_cleanup.call_args.args
        assert {str(file_id) for file_id in called_file_ids} == {str(file_id) for file_id in file_id_by_index.values()}
        info_records = [record for record in caplog.records if record.levelno == logging.INFO]
        assert len(info_records) == 2


class TestDeleteDraftVariableOffloadData:
    """Test the Offload data cleanup functionality."""

    @patch("extensions.ext_storage.storage")
    def test_delete_draft_variable_offload_data_success(self, mock_storage, db_session_with_containers: Session):
        """Test successful deletion of offload data."""
        tenant, app = _create_tenant_and_app(db_session_with_containers)
        offload_data = _create_offload_data(db_session_with_containers, tenant_id=tenant.id, app_id=app.id, count=3)
        file_ids = [variable_file.id for variable_file in offload_data["variable_files"]]
        upload_file_keys = [upload_file.key for upload_file in offload_data["upload_files"]]
        upload_file_ids = [upload_file.id for upload_file in offload_data["upload_files"]]

        result = _delete_draft_variable_offload_data(file_ids, session_maker=session_factory.get_session_maker())

        assert result == 3
        expected_storage_calls = [call(storage_key) for storage_key in upload_file_keys]
        mock_storage.delete.assert_has_calls(expected_storage_calls, any_order=True)

        remaining_var_files_count = db_session_with_containers.scalar(
            select(func.count())
            .select_from(WorkflowDraftVariableFile)
            .where(WorkflowDraftVariableFile.id.in_(file_ids))
        )
        remaining_upload_files_count = db_session_with_containers.scalar(
            select(func.count()).select_from(UploadFile).where(UploadFile.id.in_(upload_file_ids))
        )
        assert remaining_var_files_count == 0
        assert remaining_upload_files_count == 0

    @patch("extensions.ext_storage.storage")
    def test_delete_draft_variable_offload_data_storage_failure(
        self, mock_storage, db_session_with_containers: Session
    ):
        """A storage failure preserves every owner row and key for the task retry."""
        tenant, app = _create_tenant_and_app(db_session_with_containers)
        offload_data = _create_offload_data(db_session_with_containers, tenant_id=tenant.id, app_id=app.id, count=2)
        file_ids = [variable_file.id for variable_file in offload_data["variable_files"]]
        storage_keys = [upload_file.key for upload_file in offload_data["upload_files"]]
        upload_file_ids = [upload_file.id for upload_file in offload_data["upload_files"]]

        mock_storage.delete.side_effect = RuntimeError("Storage error")

        with pytest.raises(RuntimeError, match="Storage error"):
            _delete_draft_variable_offload_data(file_ids, session_maker=session_factory.get_session_maker())

        # One failing blob must not stop the others from being attempted.
        assert sorted(call.args[0] for call in mock_storage.delete.call_args_list) == sorted(storage_keys)

        remaining_var_files_count = db_session_with_containers.scalar(
            select(func.count())
            .select_from(WorkflowDraftVariableFile)
            .where(WorkflowDraftVariableFile.id.in_(file_ids))
        )
        remaining_upload_files_count = db_session_with_containers.scalar(
            select(func.count()).select_from(UploadFile).where(UploadFile.id.in_(upload_file_ids))
        )
        assert remaining_var_files_count == 2
        assert remaining_upload_files_count == 2

        mock_storage.reset_mock()
        mock_storage.delete.side_effect = [FileNotFoundError(storage_keys[0]), None]
        assert _delete_draft_variable_offload_data(file_ids, session_maker=session_factory.get_session_maker()) == 2

        db_session_with_containers.expire_all()
        assert (
            db_session_with_containers.scalars(
                select(WorkflowDraftVariableFile).where(WorkflowDraftVariableFile.id.in_(file_ids))
            ).all()
            == []
        )
        assert (
            db_session_with_containers.scalars(select(UploadFile).where(UploadFile.id.in_(upload_file_ids))).all() == []
        )
        assert mock_storage.delete.call_count == 2

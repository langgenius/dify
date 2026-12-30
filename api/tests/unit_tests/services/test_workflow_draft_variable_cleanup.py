import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import cast
from unittest.mock import patch

import pytest
from sqlalchemy import Table, create_engine, func, select
from sqlalchemy.orm import Session

from extensions.storage.storage_type import StorageType
from factories.variable_factory import build_segment
from graphon.variables.types import SegmentType
from libs.datetime_utils import naive_utc_now
from models.enums import CreatorUserRole
from models.model import UploadFile
from models.workflow import WorkflowDraftVariable, WorkflowDraftVariableFile
from services.workflow_draft_variable_service import WorkflowDraftVariableService


@dataclass(frozen=True)
class OffloadedVariable:
    variable: WorkflowDraftVariable
    variable_id: str
    variable_file_id: str
    upload_file_id: str
    storage_key: str


@pytest.fixture
def sqlite_session() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    for table in (UploadFile.__table__, WorkflowDraftVariableFile.__table__, WorkflowDraftVariable.__table__):
        cast(Table, table).create(engine)

    with Session(engine) as session:
        yield session


def _create_offloaded_variable(
    session: Session,
    *,
    app_id: str,
    user_id: str,
    node_id: str,
    name: str,
) -> OffloadedVariable:
    tenant_id = str(uuid.uuid4())
    storage_key = f"draft-variables/{uuid.uuid4()}.json"
    upload_file = UploadFile(
        tenant_id=tenant_id,
        storage_type=StorageType.LOCAL,
        key=storage_key,
        name="offload.json",
        size=2,
        extension="json",
        mime_type="application/json",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=user_id,
        created_at=naive_utc_now(),
        used=True,
        used_by=user_id,
        used_at=naive_utc_now(),
    )
    variable_file = WorkflowDraftVariableFile(
        upload_file_id=upload_file.id,
        value_type=SegmentType.OBJECT,
        tenant_id=tenant_id,
        app_id=app_id,
        user_id=user_id,
        size=2,
        length=None,
    )
    variable = WorkflowDraftVariable.new_node_variable(
        app_id=app_id,
        user_id=user_id,
        node_id=node_id,
        name=name,
        value=build_segment({"truncated": True}),
        visible=True,
        node_execution_id=str(uuid.uuid4()),
    )
    variable.file_id = variable_file.id
    session.add_all([upload_file, variable_file, variable])
    session.commit()
    return OffloadedVariable(
        variable=variable,
        variable_id=variable.id,
        variable_file_id=variable_file.id,
        upload_file_id=upload_file.id,
        storage_key=storage_key,
    )


def _row_exists(session: Session, model: type, row_id: str) -> bool:
    return bool(session.scalar(select(func.count()).select_from(model).where(model.id == row_id)))


def test_delete_app_workflow_variables_cleans_only_matching_offloaded_variables(sqlite_session: Session) -> None:
    app_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    target = _create_offloaded_variable(
        sqlite_session,
        app_id=app_id,
        user_id=user_id,
        node_id="node-1",
        name="target",
    )
    survivor = _create_offloaded_variable(
        sqlite_session,
        app_id=str(uuid.uuid4()),
        user_id=user_id,
        node_id="node-1",
        name="survivor",
    )

    service = WorkflowDraftVariableService(sqlite_session)
    with patch("services.workflow_draft_variable_service.storage.delete") as delete_storage:
        service.delete_app_workflow_variables(app_id)
        sqlite_session.commit()

    assert not _row_exists(sqlite_session, WorkflowDraftVariable, target.variable_id)
    assert not _row_exists(sqlite_session, WorkflowDraftVariableFile, target.variable_file_id)
    assert not _row_exists(sqlite_session, UploadFile, target.upload_file_id)
    assert _row_exists(sqlite_session, WorkflowDraftVariable, survivor.variable_id)
    assert _row_exists(sqlite_session, WorkflowDraftVariableFile, survivor.variable_file_id)
    assert _row_exists(sqlite_session, UploadFile, survivor.upload_file_id)
    delete_storage.assert_called_once_with(target.storage_key)

from uuid import uuid4

import pytest
from sqlalchemy.orm import Session, sessionmaker

from graphon.variables import StringSegment
from graphon.variables.types import SegmentType
from models import UploadFile
from models.workflow import WorkflowDraftVariable, WorkflowDraftVariableFile
from repositories.workflow.runtime_variable_repository import WorkflowDraftVariableRepository
from services.workflow.draft_variable_contracts import DraftVariableFileWriteCommand
from services.workflow.variable_contracts import DraftVariableChangedError
from tests.helpers.unit.model_factories import make_upload_file


def node_value(
    *, user: str = "editor", node: str = "node", value: str = "original", file_id: str | None = None
) -> WorkflowDraftVariable:
    variable = WorkflowDraftVariable.new_node_variable(
        app_id="app",
        user_id=user,
        node_id=node,
        name="answer",
        value=StringSegment(value=value),
        node_execution_id=str(uuid4()),
        file_id=file_id,
    )
    variable.id = str(uuid4())
    return variable


def test_edit_reset_and_delete_keep_the_owning_editor_and_revision(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = WorkflowDraftVariableRepository(sessions=sqlite_session_factory)
    variable = node_value()
    other_user = node_value(user="other-editor")
    other_node = node_value(node="other-node")
    with sqlite_session_factory.begin() as session:
        session.add_all([variable, other_user, other_node])

    first = repo.list_variables_without_values("app", 1, 1, "editor", exclude_node_ids={"other-node"})
    assert [v.id for v in first.variables] == [variable.id]
    assert first.total == 1
    assert repo.list_variables_without_values("app", 2, 1, "editor", exclude_node_ids={"other-node"}).total is None
    assert [v.id for v in repo.list_node_variables("app", "node", "editor").variables] == [variable.id]
    assert repo.get_variable(variable.id, app_id="app", user_id="other-editor") is None
    assert [v.id for v in repo.get_draft_variables_by_selectors("app", [["node", "answer"]], "editor")] == [variable.id]
    assert repo.get_draft_variables_by_selectors("app", [], "editor") == []
    snapshot = repo.get_variable(variable.id, app_id="app", user_id="editor")
    assert snapshot is not None
    edited = repo.update_variable(snapshot, name="renamed", value=StringSegment(value="edited"))
    assert (edited.name, edited.edited) == ("renamed", True)
    with pytest.raises(DraftVariableChangedError):
        repo.reset_variable(snapshot, None)
    restored = repo.reset_variable(edited, StringSegment(value="original"))
    assert restored is not None
    assert not restored.edited
    assert repo.reset_variable(restored, None) is None
    with pytest.raises(DraftVariableChangedError):
        repo.update_variable(edited, name="stale", value=None)
    assert repo.delete_variable(edited) == []
    repo.delete_variables("app", user_id="editor", node_id="other-node")
    assert repo.get_variable(other_node.id, app_id="app", user_id="editor") is None
    assert repo.get_variable(other_user.id, app_id="app", user_id="other-editor") is not None


def test_upload_becomes_eligible_for_cleanup_only_after_its_last_reference_is_deleted(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    repo = WorkflowDraftVariableRepository(sessions=sqlite_session_factory)
    upload_id, file_id = str(uuid4()), str(uuid4())
    with sqlite_session_factory.begin() as session:
        session.add(make_upload_file(file_id=upload_id, tenant_id="tenant"))
    file = DraftVariableFileWriteCommand(
        id=file_id,
        tenant_id="tenant",
        app_id="app",
        user_id="editor",
        upload_file_id=upload_id,
        size=12,
        length=None,
        value_type=SegmentType.STRING,
    )
    repo.retain_files_for_cleanup([file])
    repo.retain_files_for_cleanup([file])
    assert repo.pending_file_cleanup(1, after=None) == [upload_id]
    assert repo.pending_file_cleanup(1, after=upload_id) == []
    variable = node_value(file_id=file_id)
    with sqlite_session_factory.begin() as session:
        session.add(variable)
    assert repo.pending_file_cleanup(1, after=None) == []
    assert repo.get_orphan_uploads([upload_id]) == []
    repo.delete_orphan_upload(upload_id)
    snapshot = repo.get_variable(variable.id, app_id="app", user_id="editor")
    assert snapshot is not None
    assert snapshot.variable_file is not None
    assert snapshot.variable_file.upload_file_id == upload_id
    assert repo.delete_variable(snapshot) == [upload_id]
    assert [v.id for v in repo.get_orphan_uploads([upload_id])] == [upload_id]
    repo.delete_orphan_upload(upload_id)
    repo.delete_orphan_upload(upload_id)
    with sqlite_session_factory() as session:
        assert session.get(UploadFile, upload_id) is None
        assert session.get(WorkflowDraftVariableFile, file_id) is None

"""Scope, row-lock rules and post-commit effects of the draft-variable store on SQLite."""

import json
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import override

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import DatabaseFileAccessController
from core.helper import encrypter
from domain.workflow.draft_variables import DraftVariableGroup
from enums import WorkflowKind
from enums.creator import CreatorUserRole
from factories import variable_factory
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.variables.segments import IntegerSegment, NoneSegment, SecretSegment, Segment, StringSegment
from graphon.variables.types import SegmentType
from models.model import UploadFile
from models.workflow import (
    Workflow,
    WorkflowDraftVariable,
    WorkflowDraftVariableFile,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
)
from repositories.workflow.draft_variable_repository import (
    SQLAlchemyDraftVariableRepository,
    _to_json_value,
    find_draft_workflow_id,
)
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.workflow.draft_variables.contracts import DraftVariablePatch, DraftVariableScope
from services.workflow.draft_variables.errors import (
    DraftVariableNotEditableError,
    DraftVariableNotFoundError,
    DraftVariableResetError,
    DraftVariableTypeChangedError,
    DraftWorkflowMissingError,
    InvalidDraftVariableValueError,
    SecretDraftVariableResetError,
    UnreadableDraftVariableError,
)
from tests.helpers.unit.model_factories import make_upload_file, make_workflow
from tests.helpers.unit.services.draft_variable_fakes import RecordingObjectStorage, storage_over

SCOPE = DraftVariableScope(workspace_id="tenant-1", owner_id="owner-1", user_id="account-1")
_GRAPH: dict[str, list[dict[str, object]]] = {
    "nodes": [
        {"id": "llm", "data": {"type": "llm", "title": "LLM"}},
        {"id": "assigner", "data": {"type": "assigner", "title": "Assigner"}},
    ],
    "edges": [],
}


@dataclass
class _Database:
    session_factory: sessionmaker[Session]
    store: SQLAlchemyDraftVariableRepository
    object_storage: RecordingObjectStorage

    def add_node_variable(
        self,
        value: Segment,
        *,
        name: str = "text",
        node_id: str = "llm",
        owner_id: str = SCOPE.owner_id,
        user_id: str = SCOPE.user_id,
        execution_id: str = "execution-1",
        editable: bool = True,
        file_id: str | None = None,
    ) -> str:
        variable = WorkflowDraftVariable.new_node_variable(
            app_id=owner_id,
            user_id=user_id,
            node_id=node_id,
            name=name,
            value=value,
            node_execution_id=execution_id,
            editable=editable,
            file_id=file_id,
        )
        return self._add(variable)

    def add_system_variable(self, name: str, value: Segment, *, editable: bool = True) -> str:
        return self._add(
            WorkflowDraftVariable.new_sys_variable(
                app_id=SCOPE.owner_id,
                user_id=SCOPE.user_id,
                name=name,
                value=value,
                node_execution_id="execution-1",
                editable=editable,
            )
        )

    def add_conversation_variable(self, name: str, value: Segment) -> str:
        return self._add(
            WorkflowDraftVariable.new_conversation_variable(
                app_id=SCOPE.owner_id, user_id=SCOPE.user_id, name=name, value=value
            )
        )

    def add_workflow(self, *, conversation_default: str | None = "default") -> str:
        defaults = (
            []
            if conversation_default is None
            else [
                variable_factory.build_conversation_variable_from_mapping(
                    {"id": "conversation-1", "name": "topic", "value_type": "string", "value": conversation_default}
                )
            ]
        )
        workflow = make_workflow(
            tenant_id=SCOPE.workspace_id,
            app_id=SCOPE.owner_id,
            graph=_GRAPH,
            conversation_variables=defaults,
            environment_variables=[
                variable_factory.build_environment_variable_from_mapping(
                    {"id": "environment-1", "name": "region", "value_type": "string", "value": "eu"}
                )
            ],
        )
        with self.session_factory.begin() as session:
            session.add(workflow)
            session.flush()
            return workflow.id

    def add_execution(self, outputs: dict[str, object], *, execution_id: str = "execution-1") -> None:
        with self.session_factory.begin() as session:
            session.add(
                WorkflowNodeExecutionModel(
                    id=execution_id,
                    tenant_id=SCOPE.workspace_id,
                    app_id=SCOPE.owner_id,
                    workflow_id="workflow-1",
                    triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
                    index=1,
                    node_id="llm",
                    node_type="llm",
                    title="LLM",
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by=SCOPE.user_id,
                    outputs=json.dumps(outputs),
                )
            )

    def add_offloaded_value(self, *, with_upload_file: bool = True) -> str:
        """Create the rows that hold a truncated variable's complete value; return the variable-file id."""
        with self.session_factory.begin() as session:
            upload_file = make_upload_file(tenant_id=SCOPE.workspace_id, key="draft/full-value.json")
            if with_upload_file:
                session.add(upload_file)
                session.flush()
            variable_file = WorkflowDraftVariableFile(
                tenant_id=SCOPE.workspace_id,
                app_id=SCOPE.owner_id,
                user_id=SCOPE.user_id,
                upload_file_id=upload_file.id if with_upload_file else "00000000-0000-0000-0000-000000000000",
                size=2048,
                length=None,
                value_type=StringSegment(value="").value_type,
            )
            session.add(variable_file)
            session.flush()
            return variable_file.id

    def variable(self, variable_id: str) -> WorkflowDraftVariable | None:
        with self.session_factory() as session:
            return session.get(WorkflowDraftVariable, variable_id)

    def _add(self, variable: WorkflowDraftVariable) -> str:
        with self.session_factory.begin() as session:
            session.add(variable)
            session.flush()
            return variable.id


def _repository(
    session_factory: sessionmaker[Session], object_storage: RecordingObjectStorage
) -> SQLAlchemyDraftVariableRepository:
    return SQLAlchemyDraftVariableRepository(
        session_factory=session_factory,
        node_executions=WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(session_factory),
        file_access=DatabaseFileAccessController(),
        storage=storage_over(object_storage),
    )


@pytest.fixture
def database(sqlite_session_factory: sessionmaker[Session]) -> _Database:
    object_storage = RecordingObjectStorage()
    return _Database(
        session_factory=sqlite_session_factory,
        store=_repository(sqlite_session_factory, object_storage),
        object_storage=object_storage,
    )


def test_group_vocabulary_matches_the_reserved_node_ids_of_the_runtime() -> None:
    from core.workflow.variable_prefixes import CONVERSATION_VARIABLE_NODE_ID, SYSTEM_VARIABLE_NODE_ID

    assert DraftVariableGroup.SYSTEM.reserved_node_id == SYSTEM_VARIABLE_NODE_ID
    assert DraftVariableGroup.CONVERSATION.reserved_node_id == CONVERSATION_VARIABLE_NODE_ID


def test_page_is_scoped_to_owner_and_member_and_counts_only_the_first_page(database: _Database) -> None:
    mine = [database.add_node_variable(StringSegment(value=str(index)), name=f"v{index}") for index in range(3)]
    database.add_node_variable(StringSegment(value="x"), owner_id="owner-2")
    database.add_node_variable(StringSegment(value="x"), user_id="account-2")

    first = database.store.page(SCOPE, page=1, limit=2)
    second = database.store.page(SCOPE, page=2, limit=2)

    assert first.total == 3
    assert second.total is None
    assert {item.id for item in first.items + second.items} == set(mine)
    assert all(item.type is DraftVariableGroup.NODE for item in first.items)


def test_hidden_groups_are_left_out_of_lists_and_not_found_by_identifier(database: _Database) -> None:
    node_variable = database.add_node_variable(StringSegment(value="kept"))
    system_variable = database.add_system_variable("query", StringSegment(value="hidden"))
    scope = DraftVariableScope(
        workspace_id=SCOPE.workspace_id,
        owner_id=SCOPE.owner_id,
        user_id=SCOPE.user_id,
        hidden_groups=frozenset({DraftVariableGroup.SYSTEM, DraftVariableGroup.CONVERSATION}),
    )

    assert [item.id for item in database.store.page(scope, page=1, limit=20).items] == [node_variable]
    assert database.store.list_node(scope, "sys") == ()
    with pytest.raises(DraftVariableNotFoundError):
        database.store.get(scope, system_variable)
    with pytest.raises(DraftVariableNotFoundError):
        database.store.delete(scope, system_variable)
    assert database.variable(system_variable) is not None


@pytest.mark.parametrize(
    "scope",
    [
        DraftVariableScope(workspace_id="tenant-1", owner_id="owner-2", user_id="account-1"),
        DraftVariableScope(workspace_id="tenant-1", owner_id="owner-1", user_id="account-2"),
    ],
    ids=["other-owner", "other-member"],
)
def test_a_variable_outside_the_scope_is_not_found(database: _Database, scope: DraftVariableScope) -> None:
    variable_id = database.add_node_variable(StringSegment(value="mine"))

    for operation in (
        lambda: database.store.get(scope, variable_id),
        lambda: database.store.update(scope, variable_id, DraftVariablePatch(name="renamed", value=None)),
        lambda: database.store.delete(scope, variable_id),
    ):
        with pytest.raises(DraftVariableNotFoundError, match=f"variable not found, id={variable_id}"):
            operation()
    assert database.variable(variable_id) is not None


def test_get_decodes_the_value_and_reports_the_stored_type(database: _Database) -> None:
    variable_id = database.add_node_variable(IntegerSegment(value=7), name="count")

    detail = database.store.get(SCOPE, variable_id)

    assert (detail.name, detail.value, detail.value_type) == ("count", 7, "number")
    assert detail.selector == ("llm", "count")
    assert (detail.edited, detail.is_truncated, detail.full_content) == (False, False, None)


def test_get_describes_the_offloaded_full_content(database: _Database) -> None:
    variable_id = database.add_node_variable(StringSegment(value="tr..."), file_id=database.add_offloaded_value())

    detail = database.store.get(SCOPE, variable_id)

    assert detail.is_truncated
    assert detail.full_content is not None
    assert (detail.full_content.size_bytes, detail.full_content.value_type) == (2048, "string")


def test_a_truncated_variable_whose_full_content_record_is_gone_cannot_be_read(database: _Database) -> None:
    variable_id = database.add_node_variable(
        StringSegment(value="tr..."), file_id="00000000-0000-0000-0000-000000000000"
    )

    with pytest.raises(UnreadableDraftVariableError, match="the record of its full content is missing"):
        database.store.get(SCOPE, variable_id)
    with pytest.raises(UnreadableDraftVariableError):
        database.store.list_node(SCOPE, "llm")
    assert [item.id for item in database.store.page(SCOPE, page=1, limit=20).items] == [variable_id]


@pytest.mark.parametrize("value", [{1: "a"}, {"a": {"b": b"raw"}}, [object()]])
def test_a_value_json_cannot_carry_is_rejected_instead_of_turned_into_text(value: object) -> None:
    with pytest.raises(TypeError, match="is not JSON"):
        _to_json_value(value)


def test_update_changes_name_and_value_and_marks_the_variable_edited(database: _Database) -> None:
    variable_id = database.add_node_variable(StringSegment(value="old"))

    detail = database.store.update(SCOPE, variable_id, DraftVariablePatch(name="answer", value="new"))

    assert (detail.name, detail.value, detail.edited, detail.selector) == ("answer", "new", True, ("llm", "answer"))
    assert database.store.get(SCOPE, variable_id).value == "new"


def test_update_rejects_a_read_only_variable(database: _Database) -> None:
    variable_id = database.add_node_variable(StringSegment(value="old"), editable=False)

    with pytest.raises(DraftVariableNotEditableError, match=f"variable not support updating, id={variable_id}"):
        database.store.update(SCOPE, variable_id, DraftVariablePatch(name=None, value="new"))
    assert database.store.get(SCOPE, variable_id).value == "old"


def test_update_rejects_a_value_that_does_not_fit_the_stored_type(database: _Database) -> None:
    variable_id = database.add_node_variable(IntegerSegment(value=1))

    with pytest.raises(InvalidDraftVariableValueError):
        database.store.update(SCOPE, variable_id, DraftVariablePatch(name=None, value="text"))
    assert database.store.get(SCOPE, variable_id).value == 1


def test_update_accepts_an_uploaded_file_of_the_workspace_for_an_owner_that_is_not_an_app(database: _Database) -> None:
    """Pipelines and snippets have no ``apps`` row; the file is checked against the workspace only."""
    with database.session_factory.begin() as session:
        upload_file = make_upload_file(tenant_id=SCOPE.workspace_id, name="notes.txt")
        session.add(upload_file)
        session.flush()
        upload_file_id = upload_file.id
    variable_id = database.add_node_variable(NoneSegment(), name="attachment")
    with database.session_factory.begin() as session:
        stored = session.get_one(WorkflowDraftVariable, variable_id)
        stored.value_type = SegmentType.FILE

    updated = database.store.update(
        SCOPE,
        variable_id,
        DraftVariablePatch(
            name=None, value={"transfer_method": "local_file", "upload_file_id": upload_file_id, "type": "document"}
        ),
    )

    assert updated.edited is True
    assert isinstance(updated.value, dict)
    assert upload_file_id in json.dumps(updated.value)


def test_update_rejects_an_uploaded_file_of_another_workspace(database: _Database) -> None:
    with database.session_factory.begin() as session:
        upload_file = make_upload_file(tenant_id="tenant-2")
        session.add(upload_file)
        session.flush()
        upload_file_id = upload_file.id
    variable_id = database.add_node_variable(NoneSegment(), name="attachment")
    with database.session_factory.begin() as session:
        stored = session.get_one(WorkflowDraftVariable, variable_id)
        stored.value_type = SegmentType.FILE

    with pytest.raises(InvalidDraftVariableValueError):
        database.store.update(
            SCOPE,
            variable_id,
            DraftVariablePatch(
                name=None,
                value={"transfer_method": "local_file", "upload_file_id": upload_file_id, "type": "document"},
            ),
        )


class _RerunBeforeWrite(sessionmaker[Session]):
    """Sessions of an editor whose variable a run rewrites after it was read and before it is locked."""

    rerun: Callable[[], None]

    @override
    def begin(self) -> AbstractContextManager[Session]:
        self.rerun()
        return super().begin()


def test_update_reports_a_type_changed_by_a_rerun_while_the_value_was_built(database: _Database) -> None:
    variable_id = database.add_node_variable(IntegerSegment(value=1))

    def rerun() -> None:
        with database.session_factory.begin() as session:
            variable = session.get(WorkflowDraftVariable, variable_id)
            if variable is not None:
                variable.set_value(StringSegment(value="rerun"))

    interleaved = _RerunBeforeWrite(**database.session_factory.kw)
    interleaved.rerun = rerun
    store = _repository(interleaved, database.object_storage)

    with pytest.raises(DraftVariableTypeChangedError):
        store.update(SCOPE, variable_id, DraftVariablePatch(name=None, value=2))
    # A rename does not depend on the type the value was built for.
    renamed = store.update(SCOPE, variable_id, DraftVariablePatch(name="renamed", value=None))
    assert (renamed.name, renamed.value) == ("renamed", "rerun")


def test_update_rejects_a_value_of_the_wrong_type_before_locking_the_variable(database: _Database) -> None:
    variable_id = database.add_node_variable(IntegerSegment(value=1))

    with pytest.raises(InvalidDraftVariableValueError):
        database.store.update(SCOPE, variable_id, DraftVariablePatch(name=None, value="1"))


def test_update_replaces_a_stored_value_without_reading_it(database: _Database) -> None:
    variable_id = database.add_node_variable(StringSegment(value="text"))
    with database.session_factory.begin() as session:
        session.execute(update(WorkflowDraftVariable).values(value="not json"))
    with pytest.raises(ValueError, match="JSON|Expecting"):
        database.store.get(SCOPE, variable_id)

    replaced = database.store.update(SCOPE, variable_id, DraftVariablePatch(name=None, value="replaced"))

    assert replaced.value == "replaced"


def test_reset_restores_a_conversation_variable_to_the_default_defined_on_the_draft(database: _Database) -> None:
    workflow_id = database.add_workflow(conversation_default="default")
    variable_id = database.add_conversation_variable("topic", StringSegment(value="edited"))
    database.store.update(SCOPE, variable_id, DraftVariablePatch(name=None, value="again"))

    detail = database.store.reset(SCOPE, variable_id, workflow_id=workflow_id)

    assert detail is not None
    assert (detail.value, detail.edited) == ("default", False)


def test_reset_removes_a_conversation_variable_that_is_no_longer_defined(database: _Database) -> None:
    workflow_id = database.add_workflow(conversation_default=None)
    variable_id = database.add_conversation_variable("topic", StringSegment(value="edited"))

    assert database.store.reset(SCOPE, variable_id, workflow_id=workflow_id) is None
    assert database.variable(variable_id) is None


def test_reset_restores_a_node_variable_from_the_execution_that_produced_it(database: _Database) -> None:
    workflow_id = database.add_workflow()
    database.add_execution({"text": "from the run"})
    variable_id = database.add_node_variable(StringSegment(value="original"))
    database.store.update(SCOPE, variable_id, DraftVariablePatch(name=None, value="edited"))

    detail = database.store.reset(SCOPE, variable_id, workflow_id=workflow_id)

    assert detail is not None
    assert (detail.value, detail.edited) == ("from the run", False)


@pytest.mark.parametrize("outputs", [None, {"other": "value"}], ids=["no-execution", "output-absent"])
def test_reset_removes_a_node_variable_without_a_source(database: _Database, outputs: dict[str, object] | None) -> None:
    workflow_id = database.add_workflow()
    if outputs is not None:
        database.add_execution(outputs)
    variable_id = database.add_node_variable(StringSegment(value="orphan"))

    assert database.store.reset(SCOPE, variable_id, workflow_id=workflow_id) is None
    assert database.variable(variable_id) is None


def test_reset_leaves_read_only_and_assigner_variables_unchanged(database: _Database) -> None:
    workflow_id = database.add_workflow()
    database.add_execution({"text": "from the run"})
    read_only = database.add_node_variable(StringSegment(value="kept"), editable=False)
    assigned = database.add_node_variable(StringSegment(value="assigned"), node_id="assigner")

    for variable_id, expected in ((read_only, "kept"), (assigned, "assigned")):
        detail = database.store.reset(SCOPE, variable_id, workflow_id=workflow_id)
        assert detail is not None
        assert detail.value == expected


def test_reset_rejects_a_read_only_system_variable(database: _Database) -> None:
    workflow_id = database.add_workflow()
    variable_id = database.add_system_variable("workflow_id", StringSegment(value="w"))

    with pytest.raises(DraftVariableResetError, match="cannot reset system variable"):
        database.store.reset(SCOPE, variable_id, workflow_id=workflow_id)


def test_reset_rejects_a_secret_output_before_loading_it(database: _Database) -> None:
    workflow_id = database.add_workflow()
    database.add_execution({"text": "secret"})
    variable_id = database.add_node_variable(SecretSegment(value="secret"))

    with pytest.raises(SecretDraftVariableResetError):
        database.store.reset(SCOPE, variable_id, workflow_id=workflow_id)
    assert database.variable(variable_id) is not None


def test_reset_rejects_a_variable_whose_node_left_the_draft(database: _Database) -> None:
    workflow_id = database.add_workflow()
    database.add_execution({"text": "from the run"})
    variable_id = database.add_node_variable(StringSegment(value="stale"), node_id="removed-node")

    with pytest.raises(DraftVariableResetError, match="removed-node"):
        database.store.reset(SCOPE, variable_id, workflow_id=workflow_id)


def test_reset_and_environment_variables_need_the_draft_workflow(database: _Database) -> None:
    variable_id = database.add_node_variable(StringSegment(value="value"))

    with pytest.raises(DraftWorkflowMissingError):
        database.store.reset(SCOPE, variable_id, workflow_id="missing")
    with pytest.raises(DraftWorkflowMissingError):
        database.store.environment_variables(
            workspace_id=SCOPE.workspace_id, workflow_id="missing", stored_number_types=False
        )
    with pytest.raises(DraftWorkflowMissingError):
        database.store.environment_variables(
            workspace_id="tenant-2", workflow_id=database.add_workflow(), stored_number_types=False
        )


def test_delete_removes_the_stored_file_only_after_the_rows_are_committed(database: _Database) -> None:
    variable_id = database.add_node_variable(StringSegment(value="tr..."), file_id=database.add_offloaded_value())
    seen_while_removing: list[WorkflowDraftVariable | None] = []
    database.store = _repository(
        database.session_factory,
        RecordingObjectStorage(on_delete=lambda _key: seen_while_removing.append(database.variable(variable_id))),
    )

    database.store.delete(SCOPE, variable_id)

    assert seen_while_removing == [None]
    with database.session_factory() as session:
        assert session.scalar(select(UploadFile.id).where(UploadFile.key == "draft/full-value.json")) is None


def test_delete_of_an_offloaded_variable_reports_its_storage_key(database: _Database) -> None:
    variable_id = database.add_node_variable(StringSegment(value="tr..."), file_id=database.add_offloaded_value())

    database.store.delete(SCOPE, variable_id)

    assert database.object_storage.deleted == ["draft/full-value.json"]
    assert database.variable(variable_id) is None


def test_an_unreachable_object_storage_is_logged_and_does_not_fail_the_delete(
    database: _Database, caplog: pytest.LogCaptureFixture
) -> None:
    variable_id = database.add_node_variable(StringSegment(value="tr..."), file_id=database.add_offloaded_value())
    database.store = _repository(database.session_factory, RecordingObjectStorage(available=False))

    with caplog.at_level(logging.ERROR):
        database.store.delete(SCOPE, variable_id)

    assert database.variable(variable_id) is None
    assert "key=draft/full-value.json" in caplog.text


def test_delete_tolerates_an_offloaded_value_whose_upload_file_is_gone(database: _Database) -> None:
    file_id = database.add_offloaded_value(with_upload_file=False)
    variable_id = database.add_node_variable(StringSegment(value="tr..."), file_id=file_id)

    database.store.delete(SCOPE, variable_id)

    assert database.object_storage.deleted == []
    with database.session_factory() as session:
        assert session.get(WorkflowDraftVariableFile, file_id) is None


def test_delete_node_and_delete_all_stay_inside_the_member_scope(database: _Database) -> None:
    llm = database.add_node_variable(StringSegment(value="a"))
    other_node = database.add_node_variable(StringSegment(value="b"), node_id="code", name="result")
    system = database.add_system_variable("query", StringSegment(value="q"))
    foreign = database.add_node_variable(StringSegment(value="c"), user_id="account-2")

    database.store.delete_node(SCOPE, "llm")
    assert database.variable(llm) is None
    assert database.variable(other_node) is not None

    hidden_scope = DraftVariableScope(
        workspace_id=SCOPE.workspace_id,
        owner_id=SCOPE.owner_id,
        user_id=SCOPE.user_id,
        hidden_groups=frozenset({DraftVariableGroup.SYSTEM}),
    )
    database.store.delete_all(hidden_scope)
    assert database.variable(other_node) is None
    assert database.variable(system) is None
    assert database.variable(foreign) is not None


def test_conversation_defaults_fill_missing_variables_and_keep_existing_values(database: _Database) -> None:
    workflow_id = database.add_workflow(conversation_default="default")
    [created] = database.store.list_conversation_with_defaults(SCOPE, workflow_id=workflow_id)
    database.store.update(SCOPE, created.id, DraftVariablePatch(name=None, value="edited"))

    [kept] = database.store.list_conversation_with_defaults(SCOPE, workflow_id=workflow_id)

    assert (created.name, created.value) == ("topic", "default")
    assert (kept.id, kept.value) == (created.id, "edited")


def test_conversation_defaults_need_the_draft_workflow_of_the_owner(database: _Database) -> None:
    workflow_id = database.add_workflow()
    other_owner = DraftVariableScope(workspace_id=SCOPE.workspace_id, owner_id="owner-2", user_id=SCOPE.user_id)

    with pytest.raises(DraftWorkflowMissingError):
        database.store.list_conversation_with_defaults(other_owner, workflow_id=workflow_id)
    with pytest.raises(DraftWorkflowMissingError):
        database.store.list_conversation_with_defaults(SCOPE, workflow_id="missing")


def test_environment_variables_are_listed_in_the_inspector_shape(database: _Database) -> None:
    workflow_id = database.add_workflow()

    (variable,) = database.store.environment_variables(
        workspace_id=SCOPE.workspace_id, workflow_id=workflow_id, stored_number_types=False
    )

    assert (variable.id, variable.type, variable.name, variable.value, variable.value_type) == (
        "environment-1",
        "env",
        "region",
        "eu",
        "string",
    )
    assert variable.selector == ("env", "region")
    assert (variable.edited, variable.visible, variable.editable) == (False, True, True)


def test_secret_environment_variables_are_masked_without_decrypting_ciphertext(
    database: _Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbid_decrypt(*, tenant_id: str, token: str) -> str:
        raise AssertionError(f"unexpected secret decryption for {tenant_id}: {token}")

    monkeypatch.setattr(encrypter, "decrypt_token", forbid_decrypt)
    workflow = make_workflow(tenant_id=SCOPE.workspace_id, app_id=SCOPE.owner_id, graph=_GRAPH)
    workflow.set_environment_variables(
        [
            variable_factory.build_environment_variable_from_mapping(
                {"id": "environment-1", "name": "api_key", "value_type": "secret", "value": "hunter2"}
            ),
            variable_factory.build_environment_variable_from_mapping(
                {"id": "environment-2", "name": "region", "value_type": "string", "value": "eu"}
            ),
        ],
        encrypt_secret=lambda token: f"ciphertext:{token}",
    )
    with database.session_factory.begin() as session:
        session.add(workflow)
        session.flush()
        workflow_id = workflow.id

    secret_var, string_var = database.store.environment_variables(
        workspace_id=SCOPE.workspace_id, workflow_id=workflow_id, stored_number_types=False
    )

    assert (secret_var.id, secret_var.name, secret_var.value_type, secret_var.value) == (
        "environment-1",
        "api_key",
        "secret",
        encrypter.full_mask_token(),
    )
    assert (string_var.id, string_var.name, string_var.value_type, string_var.value) == (
        "environment-2",
        "region",
        "string",
        "eu",
    )


def test_legacy_persisted_env_secret_rows_are_masked_on_read_without_decryption(
    database: _Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbid_decrypt(*, tenant_id: str, token: str) -> str:
        raise AssertionError(f"unexpected secret decryption for {tenant_id}: {token}")

    monkeypatch.setattr(encrypter, "decrypt_token", forbid_decrypt)
    workflow = make_workflow(tenant_id=SCOPE.workspace_id, app_id=SCOPE.owner_id, graph=_GRAPH)
    workflow.set_environment_variables(
        [
            variable_factory.build_environment_variable_from_mapping(
                {"id": "environment-1", "name": "api_key", "value_type": "secret", "value": "hunter2"}
            ),
            variable_factory.build_environment_variable_from_mapping(
                {"id": "environment-2", "name": "region", "value_type": "string", "value": "eu"}
            ),
        ],
        encrypt_secret=lambda token: f"ciphertext:{token}",
    )
    with database.session_factory.begin() as session:
        session.add(workflow)
        session.flush()

    offloaded_file_id = database.add_offloaded_value()
    secret_row_id = database.add_node_variable(
        StringSegment(value="hunter2"),
        name="api_key",
        node_id="env",
        editable=False,
        file_id=offloaded_file_id,
    )
    orphan_row_id = database.add_node_variable(
        StringSegment(value="deleted-secret"),
        name="removed_secret",
        node_id="env",
        editable=False,
    )
    plain_row_id = database.add_node_variable(
        StringSegment(value="eu"),
        name="region",
        node_id="env",
        editable=False,
    )

    listed = {item.name: item for item in database.store.list_node(SCOPE, "env")}
    assert listed["api_key"].value == encrypter.full_mask_token()
    assert listed["api_key"].is_truncated is False
    assert listed["api_key"].full_content is None
    assert listed["removed_secret"].value == encrypter.full_mask_token()
    assert listed["region"].value == "eu"

    secret_detail = database.store.get(SCOPE, secret_row_id)
    assert secret_detail.value == encrypter.full_mask_token()
    assert secret_detail.is_truncated is False
    assert secret_detail.full_content is None
    assert database.store.get(SCOPE, orphan_row_id).value == encrypter.full_mask_token()
    assert database.store.get(SCOPE, plain_row_id).value == "eu"


def test_legacy_env_rows_mask_fail_closed_when_draft_workflow_is_missing(database: _Database) -> None:
    row_id = database.add_node_variable(
        StringSegment(value="maybe-secret"),
        name="api_key",
        node_id="env",
        editable=False,
    )

    listed = database.store.list_node(SCOPE, "env")
    assert len(listed) == 1
    assert listed[0].value == encrypter.full_mask_token()
    assert database.store.get(SCOPE, row_id).value == encrypter.full_mask_token()


def test_stored_secret_segment_node_variable_is_masked_on_read(database: _Database) -> None:
    offloaded_file_id = database.add_offloaded_value()
    row_id = database.add_node_variable(
        SecretSegment(value="secret-node-output"),
        name="token",
        node_id="node-1",
        editable=False,
        file_id=offloaded_file_id,
    )

    listed = database.store.list_node(SCOPE, "node-1")
    assert len(listed) == 1
    assert listed[0].value == encrypter.full_mask_token()
    assert listed[0].is_truncated is False
    assert listed[0].full_content is None

    detail = database.store.get(SCOPE, row_id)
    assert detail.value == encrypter.full_mask_token()
    assert detail.is_truncated is False
    assert detail.full_content is None


def test_numeric_environment_variables_report_number_unless_stored_types_are_asked_for(database: _Database) -> None:
    workflow = make_workflow(
        tenant_id=SCOPE.workspace_id,
        app_id=SCOPE.owner_id,
        graph=_GRAPH,
        environment_variables=[
            variable_factory.build_environment_variable_from_mapping(
                {"id": "environment-1", "name": "retries", "value_type": "integer", "value": 3}
            ),
            variable_factory.build_environment_variable_from_mapping(
                {"id": "environment-2", "name": "ratio", "value_type": "float", "value": 0.5}
            ),
            variable_factory.build_environment_variable_from_mapping(
                {"id": "environment-3", "name": "region", "value_type": "string", "value": "eu"}
            ),
        ],
    )
    with database.session_factory.begin() as session:
        session.add(workflow)
        session.flush()
        workflow_id = workflow.id

    exposed = database.store.environment_variables(
        workspace_id=SCOPE.workspace_id, workflow_id=workflow_id, stored_number_types=False
    )
    stored = database.store.environment_variables(
        workspace_id=SCOPE.workspace_id, workflow_id=workflow_id, stored_number_types=True
    )

    assert [variable.value_type for variable in exposed] == ["number", "number", "string"]
    assert [variable.value_type for variable in stored] == ["integer", "float", "string"]


def test_find_draft_workflow_id_matches_owner_tenant_version_and_kind(database: _Database) -> None:
    workflow_id = database.add_workflow()
    with database.session_factory.begin() as session:
        session.add(make_workflow(tenant_id=SCOPE.workspace_id, app_id=SCOPE.owner_id, version="2026-01-01"))

    with database.session_factory() as session:
        assert find_draft_workflow_id(session, tenant_id=SCOPE.workspace_id, owner_id=SCOPE.owner_id) == workflow_id
        assert find_draft_workflow_id(session, tenant_id="tenant-2", owner_id=SCOPE.owner_id) is None
        assert (
            find_draft_workflow_id(
                session, tenant_id=SCOPE.workspace_id, owner_id=SCOPE.owner_id, kind=WorkflowKind.SNIPPET
            )
            is None
        )
        assert session.get(Workflow, workflow_id) is not None

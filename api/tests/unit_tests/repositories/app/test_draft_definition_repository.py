"""Definition edits of an app draft on SQLite."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from factories import variable_factory
from models.workflow import Workflow
from repositories.app.draft_definition_repository import SQLAlchemyAppDraftDefinitionRepository
from services.app.draft_definition_contracts import DraftDefinitionTarget, VariableDefinition
from services.app.draft_definition_errors import AppDraftMissingError, InvalidVariableDefinitionError
from tests.helpers.unit.model_factories import make_workflow

TARGET = DraftDefinitionTarget(workspace_id="tenant-1", app_id="app-1", editor_id="editor-1")


def _definition(variable_id: str, name: str, value: str = "v") -> VariableDefinition:
    return {"id": variable_id, "name": name, "value_type": "string", "value": value}


@pytest.fixture
def repository(sqlite_session_factory: sessionmaker[Session]) -> SQLAlchemyAppDraftDefinitionRepository:
    return SQLAlchemyAppDraftDefinitionRepository(session_factory=sqlite_session_factory)


@pytest.fixture
def draft(sqlite_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    """A draft that defines conversation variable ``topic`` and environment variables A, B and C."""
    workflow = make_workflow(
        tenant_id=TARGET.workspace_id,
        app_id=TARGET.app_id,
        created_by="creator-1",
        conversation_variables=[
            variable_factory.build_conversation_variable_from_mapping(_definition("conversation-1", "topic"))
        ],
        environment_variables=[
            variable_factory.build_environment_variable_from_mapping(_definition(variable_id, name))
            for variable_id, name in (("a", "A"), ("b", "B"), ("c", "C"))
        ],
    )
    with sqlite_session_factory.begin() as session:
        session.add(workflow)
    return sqlite_session_factory


def _stored(session_factory: sessionmaker[Session]) -> Workflow:
    with session_factory() as session:
        workflow = session.scalar(select(Workflow).where(Workflow.app_id == TARGET.app_id))
        if workflow is None:
            raise LookupError("draft workflow is missing")
        return workflow


def _environment(session_factory: sessionmaker[Session]) -> list[tuple[str, str, object]]:
    return [(variable.id, variable.name, variable.value) for variable in _stored(session_factory).environment_variables]


def test_conversation_variables_are_replaced_and_the_editor_is_recorded(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    repository.replace_conversation_variables(TARGET, [_definition("conversation-2", "language", "en")])

    workflow = _stored(draft)
    assert [(variable.id, variable.name, variable.value) for variable in workflow.conversation_variables] == [
        ("conversation-2", "language", "en")
    ]
    assert workflow.updated_by == "editor-1"
    assert workflow.updated_at is not None


def test_environment_variables_are_replaced_as_a_whole(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    repository.replace_environment_variables(TARGET, [_definition("d", "D", "new")])

    assert _environment(draft) == [("d", "D", "new")]
    assert _stored(draft).updated_by == "editor-1"


def test_a_replacement_environment_variable_needs_an_identifier(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    with pytest.raises(InvalidVariableDefinitionError, match="environment variable require a unique id"):
        repository.replace_environment_variables(TARGET, [_definition("", "D")])

    assert [variable_id for variable_id, _, _ in _environment(draft)] == ["a", "b", "c"]


def test_an_environment_patch_keeps_untouched_variables_and_their_order(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    repository.patch_environment_variables(TARGET, [_definition("d", "D"), _definition("b", "B", "changed")], ["c"])

    assert _environment(draft) == [("a", "A", "v"), ("b", "B", "changed"), ("d", "D", "v")]
    assert _stored(draft).updated_by == "editor-1"


def test_a_rejected_environment_patch_leaves_the_draft_unchanged(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session]
) -> None:
    with pytest.raises(InvalidVariableDefinitionError, match="Environment variable names must be unique"):
        repository.patch_environment_variables(TARGET, [_definition("d", "A")], [])

    assert _environment(draft) == [("a", "A", "v"), ("b", "B", "v"), ("c", "C", "v")]
    assert _stored(draft).updated_by is None


def test_a_malformed_definition_is_rejected_before_the_draft_is_read(
    repository: SQLAlchemyAppDraftDefinitionRepository,
) -> None:
    malformed: VariableDefinition = {"id": "d", "name": "D", "value": "v"}

    with pytest.raises(InvalidVariableDefinitionError):
        repository.replace_conversation_variables(TARGET, [malformed])
    with pytest.raises(InvalidVariableDefinitionError):
        repository.replace_environment_variables(TARGET, [malformed])
    with pytest.raises(InvalidVariableDefinitionError):
        repository.patch_environment_variables(TARGET, [malformed], [])


@pytest.mark.parametrize(
    "target",
    [
        DraftDefinitionTarget(workspace_id="tenant-1", app_id="app-2", editor_id="editor-1"),
        DraftDefinitionTarget(workspace_id="tenant-2", app_id="app-1", editor_id="editor-1"),
    ],
    ids=["app without a draft", "draft of another workspace"],
)
def test_an_edit_needs_the_draft_workflow_of_the_app_in_the_workspace(
    repository: SQLAlchemyAppDraftDefinitionRepository, draft: sessionmaker[Session], target: DraftDefinitionTarget
) -> None:
    with pytest.raises(AppDraftMissingError):
        repository.replace_conversation_variables(target, [])
    with pytest.raises(AppDraftMissingError):
        repository.replace_environment_variables(target, [])
    with pytest.raises(AppDraftMissingError):
        repository.patch_environment_variables(target, [], [])

    assert [variable_id for variable_id, _, _ in _environment(draft)] == ["a", "b", "c"]


def test_a_published_version_is_never_edited(
    repository: SQLAlchemyAppDraftDefinitionRepository, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_workflow(tenant_id=TARGET.workspace_id, app_id=TARGET.app_id, version="2026-01-01"))

    with pytest.raises(AppDraftMissingError):
        repository.replace_environment_variables(TARGET, [_definition("d", "D")])

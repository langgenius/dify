"""Wiring of the draft-variable use cases and the post-commit storage cleanup."""

import logging
from collections.abc import Generator
from typing import override

import pytest
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.draft_variables import build_draft_variable_services
from extensions.ext_storage import Storage
from extensions.storage.base_storage import BaseStorage
from graphon.variables.segments import StringSegment
from models.workflow import WorkflowDraftVariable, WorkflowDraftVariableFile
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app.draft_definition_repository import SQLAlchemyAppDraftDefinitions
from repositories.knowledge.rag_pipeline_repository import SQLAlchemyPipelineDraftOwners
from repositories.snippet.draft_owner_repository import SQLAlchemySnippetDraftOwners
from repositories.workflow.draft_variable_repository import SQLAlchemyDraftVariableStore
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app.draft_definitions import AppDraftDefinitions
from services.app.draft_variables import AppDraftVariables
from services.rag_pipeline.draft_variables import PipelineDraftVariables
from services.snippet.draft_variables import SnippetDraftVariables
from services.workflow.draft_variables.contracts import DraftVariableScope
from tests.helpers.unit.model_factories import make_upload_file

_SCOPE = DraftVariableScope(tenant_id="tenant-1", owner_id="owner-1", user_id="account-1")


class _RecordingStorage(BaseStorage):
    """Object storage that records deletions and can be made unavailable."""

    def __init__(self, *, available: bool) -> None:
        self._available = available
        self.deleted: list[str] = []

    @override
    def save(self, filename: str, data: bytes) -> None:
        raise NotImplementedError

    @override
    def load_once(self, filename: str) -> bytes:
        raise NotImplementedError

    @override
    def load_stream(self, filename: str) -> Generator[bytes]:
        raise NotImplementedError

    @override
    def download(self, filename: str, target_filepath: str) -> None:
        raise NotImplementedError

    @override
    def exists(self, filename: str) -> bool:
        raise NotImplementedError

    @override
    def delete(self, filename: str) -> None:
        if not self._available:
            raise ConnectionError("object storage is unreachable")
        self.deleted.append(filename)


def _storage(runner: BaseStorage) -> Storage:
    storage = Storage()
    storage.storage_runner = runner
    return storage


def _add_offloaded_variable(session_factory: sessionmaker[Session]) -> str:
    with session_factory.begin() as session:
        upload_file = make_upload_file(tenant_id=_SCOPE.tenant_id, key="draft/full-value.json")
        session.add(upload_file)
        session.flush()
        variable_file = WorkflowDraftVariableFile(
            tenant_id=_SCOPE.tenant_id,
            app_id=_SCOPE.owner_id,
            user_id=_SCOPE.user_id,
            upload_file_id=upload_file.id,
            size=2048,
            length=None,
            value_type=StringSegment(value="").value_type,
        )
        session.add(variable_file)
        session.flush()
        variable = WorkflowDraftVariable.new_node_variable(
            app_id=_SCOPE.owner_id,
            user_id=_SCOPE.user_id,
            node_id="llm",
            name="text",
            value=StringSegment(value="tr..."),
            node_execution_id="execution-1",
            file_id=variable_file.id,
        )
        session.add(variable)
        session.flush()
        return variable.id


def test_each_owner_gets_its_own_use_case_over_one_shared_store(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    node_executions = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(sqlite_session_factory)
    storage = _storage(_RecordingStorage(available=True))
    app_owners = ConsoleAppRepository(session_factory=sqlite_session_factory)

    services = build_draft_variable_services(
        database_client=sqlite_session_factory,
        app_owners=app_owners,
        app_references=app_owners,
        node_executions=node_executions,
        storage=storage,
    )

    assert isinstance(services.apps, AppDraftVariables)
    assert isinstance(services.snippets, SnippetDraftVariables)
    assert isinstance(services.pipelines, PipelineDraftVariables)
    assert services.apps._owners is app_owners
    assert isinstance(services.app_definitions, AppDraftDefinitions)
    assert services.app_definitions._apps is app_owners
    assert isinstance(services.app_definitions._definitions, SQLAlchemyAppDraftDefinitions)
    assert services.app_definitions._definitions._session_factory is sqlite_session_factory
    assert isinstance(services.snippets._owners, SQLAlchemySnippetDraftOwners)
    assert isinstance(services.pipelines._owners, SQLAlchemyPipelineDraftOwners)
    assert services.apps._variables is services.snippets._variables is services.pipelines._variables
    store = services.apps._variables._store
    assert isinstance(store, SQLAlchemyDraftVariableStore)
    assert store._session_factory is sqlite_session_factory
    assert store._node_executions is node_executions
    assert store._storage is storage


def test_deleting_a_variable_removes_its_stored_value_from_object_storage(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    runner = _RecordingStorage(available=True)
    services = build_draft_variable_services(
        database_client=sqlite_session_factory,
        app_owners=ConsoleAppRepository(session_factory=sqlite_session_factory),
        app_references=ConsoleAppRepository(session_factory=sqlite_session_factory),
        node_executions=WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(sqlite_session_factory),
        storage=_storage(runner),
    )
    variable_id = _add_offloaded_variable(sqlite_session_factory)

    services.apps._variables.delete(_SCOPE, variable_id)

    assert runner.deleted == ["draft/full-value.json"]


def test_an_unreachable_object_storage_is_logged_and_does_not_fail_the_delete(
    sqlite_session_factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    services = build_draft_variable_services(
        database_client=sqlite_session_factory,
        app_owners=ConsoleAppRepository(session_factory=sqlite_session_factory),
        app_references=ConsoleAppRepository(session_factory=sqlite_session_factory),
        node_executions=WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(sqlite_session_factory),
        storage=_storage(_RecordingStorage(available=False)),
    )
    variable_id = _add_offloaded_variable(sqlite_session_factory)

    with caplog.at_level(logging.ERROR):
        services.apps._variables.delete(_SCOPE, variable_id)

    with sqlite_session_factory() as session:
        assert session.get(WorkflowDraftVariable, variable_id) is None
    assert "key=draft/full-value.json" in caplog.text

"""Wiring of the draft-variable services."""

from sqlalchemy.orm import Session, sessionmaker

from domain.workflow.draft_variables import DraftOwnerKind
from extensions.application_services.draft_variables import build_draft_variable_services
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app.draft_definition_repository import SQLAlchemyAppDraftDefinitionRepository
from repositories.knowledge.rag_pipeline.rag_pipeline_repository import SQLAlchemyPipelineDraftOwnerRepository
from repositories.snippet.draft_owner_repository import SQLAlchemySnippetDraftOwnerRepository
from repositories.workflow.draft_variable_repository import SQLAlchemyDraftVariableRepository
from repositories.workflow.factory import WorkflowRepositoryFactory
from services.app.draft_definition_service import AppDraftDefinitionService
from tests.helpers.unit.services.draft_variable_fakes import RecordingObjectStorage, storage_over


def test_each_owner_gets_its_own_service_over_one_shared_repository(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    node_executions = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(sqlite_session_factory)
    storage = storage_over(RecordingObjectStorage())
    console_apps = ConsoleAppRepository(session_factory=sqlite_session_factory)

    services = build_draft_variable_services(
        database_client=sqlite_session_factory,
        app_owners=console_apps,
        definition_apps=console_apps,
        node_executions=node_executions,
        storage=storage,
    )

    assert services.apps is not services.snippets is not services.pipelines
    assert services.apps._owner_kind is DraftOwnerKind.APP
    assert services.snippets._owner_kind is DraftOwnerKind.SNIPPET
    assert services.pipelines._owner_kind is DraftOwnerKind.PIPELINE
    assert services.apps._owners is console_apps
    assert isinstance(services.snippets._owners, SQLAlchemySnippetDraftOwnerRepository)
    assert isinstance(services.pipelines._owners, SQLAlchemyPipelineDraftOwnerRepository)
    variables = services.apps._variables
    assert variables is services.snippets._variables is services.pipelines._variables
    assert isinstance(variables, SQLAlchemyDraftVariableRepository)
    assert variables._session_factory is sqlite_session_factory
    assert variables._node_executions is node_executions
    assert variables._storage is storage
    assert isinstance(services.app_definitions, AppDraftDefinitionService)
    assert services.app_definitions._apps is console_apps
    assert isinstance(services.app_definitions._definitions, SQLAlchemyAppDraftDefinitionRepository)
    assert services.app_definitions._definitions._session_factory is sqlite_session_factory

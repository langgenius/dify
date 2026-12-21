"""Composition root for workflow draft variables: one service per kind of draft owner."""

from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import DatabaseFileAccessController
from domain.workflow.draft_variables import DraftOwnerKind
from extensions.ext_storage import Storage
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.app.draft_definition_repository import SQLAlchemyAppDraftDefinitionRepository
from repositories.knowledge.rag_pipeline.rag_pipeline_repository import SQLAlchemyPipelineDraftOwnerRepository
from repositories.snippet.draft_owner_repository import SQLAlchemySnippetDraftOwnerRepository
from repositories.workflow.draft_variable_repository import SQLAlchemyDraftVariableRepository
from services.app.draft_definition_contracts import DraftDefinitionApps
from services.app.draft_definition_service import AppDraftDefinitionService
from services.workflow.draft_variables.contracts import DraftOwnerReader
from services.workflow.draft_variables.service import DraftVariableService


@dataclass(frozen=True, slots=True)
class DraftVariableServices:
    """One service per owner kind; each is called only by its owner's transport layer.

    ``app_definitions`` edits the variable definitions stored on an app's draft workflow.
    """

    apps: DraftVariableService
    app_definitions: AppDraftDefinitionService
    snippets: DraftVariableService
    pipelines: DraftVariableService


def build_draft_variable_services(
    *,
    database_client: sessionmaker[Session],
    app_owners: DraftOwnerReader,
    definition_apps: DraftDefinitionApps,
    node_executions: DifyAPIWorkflowNodeExecutionRepository,
    storage: Storage,
) -> DraftVariableServices:
    variables = SQLAlchemyDraftVariableRepository(
        session_factory=database_client,
        node_executions=node_executions,
        file_access=DatabaseFileAccessController(),
        storage=storage,
    )
    return DraftVariableServices(
        apps=DraftVariableService(owner_kind=DraftOwnerKind.APP, owners=app_owners, variables=variables),
        app_definitions=AppDraftDefinitionService(
            apps=definition_apps,
            definitions=SQLAlchemyAppDraftDefinitionRepository(session_factory=database_client),
        ),
        snippets=DraftVariableService(
            owner_kind=DraftOwnerKind.SNIPPET,
            owners=SQLAlchemySnippetDraftOwnerRepository(session_factory=database_client),
            variables=variables,
        ),
        pipelines=DraftVariableService(
            owner_kind=DraftOwnerKind.PIPELINE,
            owners=SQLAlchemyPipelineDraftOwnerRepository(session_factory=database_client),
            variables=variables,
        ),
    )

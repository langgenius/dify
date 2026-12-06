"""Composition root for workflow draft variables and their owner use cases."""

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from core.app.file_access import DatabaseFileAccessController
from extensions.ext_storage import Storage
from repositories.api_workflow_node_execution_repository import DifyAPIWorkflowNodeExecutionRepository
from repositories.app.draft_definition_repository import SQLAlchemyAppDraftDefinitions
from repositories.knowledge.rag_pipeline_repository import SQLAlchemyPipelineDraftOwners
from repositories.snippet.draft_owner_repository import SQLAlchemySnippetDraftOwners
from repositories.workflow.draft_variable_repository import SQLAlchemyDraftVariableStore
from services.app.draft_definition_contracts import DraftDefinitionApps
from services.app.draft_definitions import AppDraftDefinitions
from services.app.draft_variables import AppDraftVariables
from services.rag_pipeline.draft_variables import PipelineDraftVariables
from services.snippet.draft_variables import SnippetDraftVariables
from services.workflow.draft_variables.contracts import DraftOwnerReader
from services.workflow.draft_variables.editing import DraftVariableEditing

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DraftVariableServices:
    """One use-case object per owner kind; each is called only by its owner's transport layer.

    ``app_definitions`` edits the variable definitions stored on an app's draft workflow.
    """

    apps: AppDraftVariables
    app_definitions: AppDraftDefinitions
    snippets: SnippetDraftVariables
    pipelines: PipelineDraftVariables


def build_draft_variable_services(
    *,
    database_client: sessionmaker[Session],
    app_owners: DraftOwnerReader,
    app_references: DraftDefinitionApps,
    node_executions: DifyAPIWorkflowNodeExecutionRepository,
    storage: Storage,
) -> DraftVariableServices:
    def remove_stored_file(key: str) -> None:
        # The variable is already deleted and committed; an orphaned object must not fail the request.
        try:
            storage.delete(key)
        except Exception:
            logger.exception("Failed to remove the stored value of a deleted draft variable, key=%s", key)

    variables = DraftVariableEditing(
        store=SQLAlchemyDraftVariableStore(
            session_factory=database_client,
            node_executions=node_executions,
            file_access=DatabaseFileAccessController(),
            storage=storage,
            delete_stored_file=remove_stored_file,
        )
    )
    return DraftVariableServices(
        apps=AppDraftVariables(owners=app_owners, variables=variables),
        app_definitions=AppDraftDefinitions(
            apps=app_references, definitions=SQLAlchemyAppDraftDefinitions(session_factory=database_client)
        ),
        snippets=SnippetDraftVariables(
            owners=SQLAlchemySnippetDraftOwners(session_factory=database_client), variables=variables
        ),
        pipelines=PipelineDraftVariables(
            owners=SQLAlchemyPipelineDraftOwners(session_factory=database_client), variables=variables
        ),
    )

"""Connect Workflow and Snippet Composer saves to legacy persistence."""

from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from repositories.workflow_agent_composer_queries import require_workflow_composer_target
from services.agent.composer_service import AgentComposerService
from services.agent.workflow_composer_store import WorkflowComposerTarget
from services.entities.agent_entities import ComposerSavePayload


class WorkflowComposerGateway:
    """Own sessions around the remaining legacy save operation.

    TODO: Move version saves and roster creation once publication binding
    authorization and App creation can run with one explicit write transaction.
    """

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        """Use the application's session factory for the remaining legacy strategies."""
        self._sessions = session_factory

    def save(
        self, context: RequestContext, target: WorkflowComposerTarget, *, node_id: str, payload: ComposerSavePayload
    ) -> dict[str, object]:
        """Save using the shared draft engine, which commits before scheduling retirement."""
        tenant_id = context.active_workspace_id
        with self._sessions() as session:
            app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            return AgentComposerService.save_workflow_composer(
                session=session,
                tenant_id=tenant_id,
                app_id=app_id,
                node_id=node_id,
                account_id=context.account_id,
                payload=payload,
            )

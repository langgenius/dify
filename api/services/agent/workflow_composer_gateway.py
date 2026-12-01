"""Connect Console workflow and snippet Composer routes to the remaining legacy operations."""

from sqlalchemy.orm import Session, sessionmaker

from machinery.context import RequestContext
from repositories.workflow_agent_composer_queries import (
    read_workflow_agent_impact,
    require_workflow_composer_target,
)
from services.agent.composer_service import AgentComposerService
from services.agent.composer_tools import list_workspace_dify_tools
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.workflow_composer_store import WorkflowAgentImpact, WorkflowComposerTarget
from services.entities.agent_entities import (
    ComposerCandidatesResponse,
    ComposerSavePayload,
    WorkflowComposerCopyFromRosterPayload,
)


class WorkflowComposerGateway:
    """Own sessions around the remaining legacy operations.

    TODO: Replace the legacy command paths once binding and snapshot writes,
    KnowledgeFS authorization, tool discovery and retirement have explicit owners.
    """

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        """Use the application's session factory for scoped reads and write transactions."""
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

    def copy_from_roster(
        self,
        context: RequestContext,
        target: WorkflowComposerTarget,
        *,
        node_id: str,
        payload: WorkflowComposerCopyFromRosterPayload,
    ) -> dict[str, object]:
        """Commit the owned inline Agent and its binding as one unit."""
        tenant_id = context.active_workspace_id
        with self._sessions.begin() as session:
            app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            return AgentComposerService.copy_workflow_composer_from_roster(
                session=session,
                tenant_id=tenant_id,
                app_id=app_id,
                node_id=node_id,
                account_id=context.account_id,
                source_agent_id=payload.source_agent_id,
                source_snapshot_id=payload.source_snapshot_id,
                idempotency_key=payload.idempotency_key,
            )

    def validate(
        self, context: RequestContext, target: WorkflowComposerTarget, *, payload: ComposerSavePayload
    ) -> dict[str, object]:
        """Validate publish rules and dataset ownership without changing the draft."""
        tenant_id = context.active_workspace_id
        with self._sessions() as session:
            require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            ComposerConfigValidator.validate_publish_payload(payload)
            AgentComposerService.validate_knowledge_datasets(
                session=session, tenant_id=tenant_id, agent_soul=payload.agent_soul
            )
        return {"result": "success", "errors": [], **AgentComposerService.collect_validation_findings(payload=payload)}

    def candidates(
        self, context: RequestContext, target: WorkflowComposerTarget, *, node_id: str
    ) -> ComposerCandidatesResponse:
        """Materialize workflow candidates before calling the workspace plugin discovery API."""
        tenant_id = context.active_workspace_id
        with self._sessions() as session:
            app_id = require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            response = AgentComposerService.prepare_workflow_candidates(
                session=session, tenant_id=tenant_id, app_id=app_id, node_id=node_id, user_id=context.account_id
            )
        tools = list_workspace_dify_tools(tenant_id=tenant_id, user_id=context.account_id)
        return AgentComposerService.attach_workflow_candidate_tools(response, tools)

    def impact(
        self, context: RequestContext, target: WorkflowComposerTarget, *, snapshot_id: str | None
    ) -> WorkflowAgentImpact:
        """Return affected bindings of the tenant snapshot, or the empty impact for no selection."""
        tenant_id = context.active_workspace_id
        with self._sessions() as session:
            require_workflow_composer_target(session, tenant_id=tenant_id, target=target)
            return read_workflow_agent_impact(session, tenant_id=tenant_id, current_snapshot_id=snapshot_id or None)

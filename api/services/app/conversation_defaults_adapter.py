"""Adapter that creates conversation draft variables through the workflow runtime's draft writer."""

from typing import override

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.workflow import Workflow
from services.app.draft_variables import ConversationDefaults
from services.workflow.draft_variables.contracts import DraftVariableScope
from services.workflow.draft_variables.errors import DraftWorkflowMissingError
from services.workflow_draft_variable_service import WorkflowDraftVariableService


class RuntimeConversationDefaults(ConversationDefaults):
    """Reuses the upsert the runtime applies before a debug run, in its own transaction."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def prefill(self, scope: DraftVariableScope, *, workflow_id: str) -> None:
        with self._session_factory.begin() as session:
            workflow = session.scalar(
                select(Workflow).where(
                    Workflow.id == workflow_id,
                    Workflow.tenant_id == scope.tenant_id,
                    Workflow.app_id == scope.owner_id,
                )
            )
            if workflow is None:
                raise DraftWorkflowMissingError
            WorkflowDraftVariableService(session).prefill_conversation_variable_default_values(
                workflow, user_id=scope.user_id
            )

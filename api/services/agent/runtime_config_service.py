from sqlalchemy.orm import Session

from models.agent_config_entities import AgentSoulConfig
from models.model import App, Conversation
from repositories.agent.agent_app_queries import (
    AgentRuntimeSnapshotUnavailableError,
    find_agent_binding_soul,
    find_agent_debug_draft_soul,
    find_published_agent_soul,
)
from services.agent.errors import AgentVersionNotFoundError


class AgentRuntimeConfigService:
    """Resolve Agent runtime Souls alongside other reads in the caller's transaction.

    Token memory, suggested questions, and legacy ASR already hold sessions for
    their App and conversation reads. Keep Soul lookup in those transactions
    while the callers still load that configuration together.
    """

    def __init__(self, session: Session) -> None:
        """Use the caller's session so reads see the same state as its conversation or App."""
        self._session = session

    def resolve_conversation_soul(
        self,
        *,
        app_model: App,
        conversation: Conversation,
        account_id: str | None,
        use_debug_draft: bool,
    ) -> AgentSoulConfig | None:
        """Resolve the admitted App and conversation's debug, bound, or published Soul in order."""
        if use_debug_draft and account_id is not None:
            draft_soul = find_agent_debug_draft_soul(
                self._session,
                tenant_id=app_model.tenant_id,
                app_id=app_model.id,
                conversation_id=conversation.id,
                account_id=account_id,
            )
            if draft_soul is not None:
                return draft_soul

        if conversation.agent_workspace_binding_id:
            binding_soul = find_agent_binding_soul(
                self._session,
                tenant_id=app_model.tenant_id,
                app_id=app_model.id,
                binding_id=conversation.agent_workspace_binding_id,
            )
            if binding_soul is not None:
                return binding_soul

        return self.get_published_soul(tenant_id=app_model.tenant_id, app_id=app_model.id)

    def get_published_soul(self, *, tenant_id: str, app_id: str) -> AgentSoulConfig | None:
        """Return the published Soul for the scoped App, preserving the missing-version error."""
        try:
            return find_published_agent_soul(self._session, tenant_id=tenant_id, app_id=app_id)
        except AgentRuntimeSnapshotUnavailableError as exc:
            raise AgentVersionNotFoundError() from exc


__all__ = ["AgentRuntimeConfigService"]

from sqlalchemy.orm import Session

from models.agent import Agent, AgentConfigDraft, AgentConfigDraftType
from repositories.agent.agent_drafts import get_or_create_agent_draft
from services.agent.build_session_store import AgentBuildAgentNotFoundError, AgentBuildBaseUnavailableError
from services.agent.errors import AgentNotFoundError, AgentVersionNotFoundError


class AgentComposerService:
    """Compatibility boundary for the legacy Agent generator's caller-owned draft transaction.

    Remove this service when the generator uses the injected Agent runtime
    persistence boundary instead of passing its SQLAlchemy session.
    """

    @classmethod
    def get_or_create_normal_agent_draft(
        cls,
        *,
        session: Session,
        tenant_id: str,
        agent: Agent,
        created_by: str | None,
    ) -> AgentConfigDraft:
        """Resolve the tenant's shared draft in the caller's transaction.

        Seed an absent draft from the active snapshot; rebase only stale
        WORKFLOW_ONLY shared drafts. Preserve the legacy not-found errors
        when the Agent or its required snapshot is unavailable. None for
        created_by means there is no audit account.
        """
        try:
            return get_or_create_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=AgentConfigDraftType.DRAFT,
                account_id=None,
                created_by=created_by,
            )
        except AgentBuildAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except AgentBuildBaseUnavailableError as exc:
            raise AgentVersionNotFoundError() from exc

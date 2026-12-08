from dataclasses import asdict
from functools import partial
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevisionOperation,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_soul_state import backfill_cli_tool_ids
from repositories.agent.agent_app_composer_queries import find_composer_agent, read_composer_state
from repositories.agent.agent_app_queries import get_app_backing_agent
from repositories.agent.agent_drafts import (
    agent_soul_matches_active_config,
    create_composer_snapshot,
    get_or_create_agent_draft,
    save_agent_draft,
)
from repositories.agent.agent_knowledge_repository import read_agent_knowledge_space_roles
from repositories.agent.agent_roster_queries import project_agent_draft_summary
from services.agent.app_composer import composer_validation_findings
from services.agent.app_composer_store import AgentComposerSnapshotMissingError
from services.agent.build_session_store import AgentBuildAgentNotFoundError, AgentBuildBaseUnavailableError
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.errors import (
    AgentNameConflictError,
    AgentNotFoundError,
    AgentVersionNotFoundError,
    InvalidComposerConfigError,
)
from services.agent.knowledge_spaces import validate_agent_knowledge_spaces
from services.entities.agent_entities import (
    AgentSoulConfig,
    ComposerSavePayload,
    ComposerSaveStrategy,
    ComposerVariant,
)
from services.knowledge_fs.product_authorization import DifyKnowledgeFSProductRBACPort


class AgentComposerService:
    """Read and stage configuration for legacy Agent App and runtime callers."""

    @classmethod
    def load_agent_app_composer(cls, *, session: Session, tenant_id: str, app_id: str) -> dict[str, Any]:
        """Read the legacy App's newest backing Agent or raise AgentNotFoundError."""
        agent = get_app_backing_agent(session, tenant_id=tenant_id, app_id=app_id, prefer_latest=True)
        if agent is None:
            raise AgentNotFoundError()
        return cls._load_agent_composer_for_agent(session=session, agent=agent)

    @classmethod
    def load_agent_composer(cls, *, session: Session, tenant_id: str, agent_id: str) -> dict[str, Any]:
        agent = cls._require_agent(session=session, tenant_id=tenant_id, agent_id=agent_id)
        return cls._load_agent_composer_for_agent(session=session, agent=agent)

    @classmethod
    def _load_agent_composer_for_agent(cls, *, session: Session, agent: Agent) -> dict[str, Any]:
        """Read effective configuration without creating or rebasing persisted drafts.

        Stale workflow-only drafts read from the current snapshot. Their draft
        metadata still describes the persisted row; write paths own rebasing.
        """
        try:
            state = read_composer_state(session, agent=agent)
        except AgentComposerSnapshotMissingError as exc:
            raise AgentVersionNotFoundError() from exc
        return {
            **asdict(state),
            "variant": ComposerVariant.AGENT_APP.value,
            "save_options": [option.value for option in state.save_options],
        }

    @classmethod
    def save_agent_app_composer(
        cls,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        account_id: str,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        try:
            with session.no_autoflush:
                return cls._save_agent_app_composer_impl(
                    session=session,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    account_id=account_id,
                    payload=payload,
                )
        except IntegrityError as exc:
            raise AgentNameConflictError() from exc

    @classmethod
    def _save_agent_app_composer_impl(
        cls,
        *,
        session: Session,
        tenant_id: str,
        app_id: str,
        account_id: str,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        if payload.variant != ComposerVariant.AGENT_APP:
            raise ValueError("Agent App composer endpoint only accepts agent_app variant")
        if payload.save_strategy != ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION:
            raise InvalidComposerConfigError(
                "Agent App composer only saves the normal draft. Use the publish endpoint to create a version."
            )
        if payload.agent_soul is None:
            raise ValueError("agent_soul is required")
        backfill_cli_tool_ids(payload.agent_soul)
        ComposerConfigValidator.validate_draft_save_payload(payload)

        validate_agent_knowledge_spaces(
            read_roles=partial(read_agent_knowledge_space_roles, session),
            rbac=DifyKnowledgeFSProductRBACPort(),
            tenant_id=tenant_id,
            account_id=account_id,
            agent_soul=payload.agent_soul,
        )

        agent = get_app_backing_agent(session, tenant_id=tenant_id, app_id=app_id, prefer_latest=True)
        if not agent:
            agent = Agent(
                tenant_id=tenant_id,
                name=payload.new_agent_name or "Untitled Agent",
                description="",
                agent_kind=AgentKind.DIFY_AGENT,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                app_id=app_id,
                backing_app_id=app_id,
                status=AgentStatus.ACTIVE,
                created_by=account_id,
                updated_by=account_id,
            )
            session.add(agent)
            session.flush()
            initial_version = create_composer_snapshot(
                session=session,
                tenant_id=tenant_id,
                agent_id=agent.id,
                account_id=account_id,
                agent_soul=AgentSoulConfig(),
                operation=AgentConfigRevisionOperation.CREATE_VERSION,
                version_note=None,
                home_snapshot_id=None,
            )
            agent.active_config_snapshot_id = initial_version.id
            agent.active_config_has_model = False
            agent.active_config_is_published = False
        return cls._save_agent_composer_for_agent(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            account_id=account_id,
            payload=payload,
        )

    @classmethod
    def _save_agent_composer_for_agent(
        cls, *, session: Session, tenant_id: str, agent: Agent, account_id: str, payload: ComposerSavePayload
    ) -> dict[str, Any]:
        if payload.agent_soul is None:
            raise ValueError("agent_soul is required")
        draft = cls._save_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            agent_soul=payload.agent_soul,
            account_id_for_audit=account_id,
        )
        agent.updated_by = account_id
        agent.active_config_is_published = agent_soul_matches_active_config(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            agent_soul=AgentSoulConfig.model_validate(draft.config_snapshot_dict),
            home_snapshot_id=draft.home_snapshot_id,
        )

        session.flush()
        state = cls.load_agent_composer(session=session, tenant_id=tenant_id, agent_id=agent.id)
        state["validation"] = cls.collect_validation_findings(payload=payload)
        return state

    @classmethod
    def collect_validation_findings(
        cls,
        *,
        payload: ComposerSavePayload,
    ) -> dict[str, Any]:
        """Collect non-blocking composer validation findings."""
        return composer_validation_findings(payload)

    @classmethod
    def get_or_create_normal_agent_draft(
        cls,
        *,
        session: Session,
        tenant_id: str,
        agent: Agent,
        created_by: str | None,
    ) -> AgentConfigDraft:
        """Resolve the normal Draft, rebasing only stale WORKFLOW_ONLY DRAFT rows whose account_id is None.

        Roster and DEBUG_BUILD Drafts are never rebased.
        """
        return cls._get_or_create_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            created_by=created_by,
        )

    @classmethod
    def _get_or_create_agent_draft(
        cls,
        *,
        session: Session,
        tenant_id: str,
        agent: Agent,
        draft_type: AgentConfigDraftType,
        account_id: str | None,
        created_by: str | None,
    ) -> AgentConfigDraft:
        """Resolve the draft in the legacy caller's transaction and preserve its error types."""
        try:
            return get_or_create_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=draft_type,
                account_id=account_id,
                created_by=created_by,
            )
        except AgentBuildAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except AgentBuildBaseUnavailableError as exc:
            raise AgentVersionNotFoundError() from exc

    @classmethod
    def _save_agent_draft(
        cls,
        *,
        session: Session,
        tenant_id: str,
        agent: Agent,
        draft_type: AgentConfigDraftType,
        account_id: str | None,
        agent_soul: AgentSoulConfig,
        account_id_for_audit: str,
    ) -> AgentConfigDraft:
        """Stage a shared or personal draft update in the legacy caller's transaction."""
        try:
            return save_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=draft_type,
                account_id=account_id,
                agent_soul=agent_soul,
                account_id_for_audit=account_id_for_audit,
            )
        except AgentBuildAgentNotFoundError as exc:
            raise AgentNotFoundError() from exc
        except AgentBuildBaseUnavailableError as exc:
            raise AgentVersionNotFoundError() from exc

    @classmethod
    def _serialize_draft(cls, draft: AgentConfigDraft | None) -> dict[str, Any] | None:
        """Return the shared draft metadata in the legacy response shape, or None if no draft was loaded."""
        return asdict(project_agent_draft_summary(draft)) if draft is not None else None

    @classmethod
    def _serialize_build_draft_state(cls, draft: AgentConfigDraft) -> dict[str, Any]:
        return {
            "variant": ComposerVariant.AGENT_APP.value,
            "draft": cls._serialize_draft(draft),
            "agent_soul": draft.config_snapshot_dict,
        }

    @classmethod
    def _require_agent(cls, *, session: Session, tenant_id: str, agent_id: str) -> Agent:
        """Read an Agent in its tenant or raise the legacy not-found error."""
        agent = find_composer_agent(session, tenant_id=tenant_id, agent_id=agent_id, agent_kind=AgentKind.DIFY_AGENT)
        if agent is None:
            raise AgentNotFoundError()
        return agent

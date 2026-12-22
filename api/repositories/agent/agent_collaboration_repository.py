"""Durable Agent CRDT adapter sharing the existing draft's transaction boundary."""

import base64
from dataclasses import asdict

from sqlalchemy.orm import Session, sessionmaker

from core.rbac import RBACPermission, RBACResourceScope
from models.agent import APP_BACKED_AGENT_SOURCES, AgentConfigDraftType, AgentKind, AgentScope, AgentStatus
from models.agent_soul_state import backfill_cli_tool_ids
from repositories.agent.agent_app_composer_queries import find_composer_agent, read_composer_state
from repositories.agent.agent_drafts import get_or_create_agent_draft
from repositories.file.upload_file_repository import lock_added_upload_file_references
from services.agent.app_composer import ComposerKnowledgeAuthorization
from services.agent.collaboration_document import decode, encode, materialize, new_document, synchronize
from services.agent.collaboration_service import (
    AgentCollaborationCheckpoint,
    AgentCollaborationDeniedError,
    AgentCollaborationInvalidUpdateError,
)
from services.agent.composer_validator import ComposerConfigValidator
from services.enterprise.rbac_service import RBACService
from services.entities.agent_entities import AgentSoulConfig, ComposerSavePayload, ComposerSaveStrategy, ComposerVariant


class AgentCollaborationRepository:
    def __init__(self, *, session_factory: sessionmaker[Session], authorize_knowledge: ComposerKnowledgeAuthorization):
        """Bind a session factory; each call owns its complete write transaction."""
        self._session_factory = session_factory
        self._authorize_knowledge = authorize_knowledge

    def authorize(self, tenant_id: str, account_id: str, agent_id: str) -> None:
        """Recheck owner scope, active status and Agent edit RBAC for each heartbeat."""
        with self._session_factory() as session:
            agent = find_composer_agent(
                session, tenant_id=tenant_id, agent_id=agent_id, agent_kind=AgentKind.DIFY_AGENT
            )
            allowed = (
                agent is not None
                and agent.scope == AgentScope.ROSTER
                and agent.source in APP_BACKED_AGENT_SOURCES
                and agent.status == AgentStatus.ACTIVE
            )
        if not allowed or not RBACService.CheckAccess.check(
            tenant_id,
            account_id,
            scene=RBACPermission.AGENT_EDIT,
            resource_type=RBACResourceScope.AGENT,
            resource_id=agent_id,
        ):
            raise AgentCollaborationDeniedError

    def synchronize(
        self, tenant_id: str, account_id: str, agent_id: str, update: str | None
    ) -> AgentCollaborationCheckpoint:
        """Atomically reconcile, merge, validate and persist one shared draft.

        Requires an authenticated editor. Parent Agent FOR UPDATE orders this
        write with all existing draft writers, publish and Build apply. Invalid
        updates, missing CRDT dependencies or lost permission roll back entirely.
        """
        self.authorize(tenant_id, account_id, agent_id)
        with self._session_factory() as session, session.begin():
            agent = find_composer_agent(
                session, tenant_id=tenant_id, agent_id=agent_id, agent_kind=AgentKind.DIFY_AGENT, for_update=True
            )
            if (
                agent is None
                or agent.scope != AgentScope.ROSTER
                or agent.source not in APP_BACKED_AGENT_SOURCES
                or agent.status != AgentStatus.ACTIVE
            ):
                raise AgentCollaborationDeniedError
            draft = get_or_create_agent_draft(
                session=session,
                tenant_id=tenant_id,
                agent=agent,
                draft_type=AgentConfigDraftType.DRAFT,
                account_id=None,
                created_by=account_id,
            )
            current = draft.config_snapshot_dict
            doc = decode(draft.collaboration_snapshot) if draft.collaboration_snapshot else new_document(current)
            synchronize(doc, current)
            if update is not None:
                try:
                    doc.import_(base64.b64decode(update, validate=True))
                    if doc.export_pending_updates() is not None:
                        raise ValueError("CRDT update is missing dependencies; resend complete history")
                    roots = doc.get_deep_value()
                    if not isinstance(roots, dict) or set(roots) - {"config", "prompt"}:
                        raise ValueError("Unknown Agent document root")
                    if "prompt" in roots and not isinstance(roots["prompt"], str):
                        raise ValueError("Agent prompt must be text")
                    soul = AgentSoulConfig.model_validate(materialize(doc))
                    backfill_cli_tool_ids(soul)
                    payload = ComposerSavePayload(
                        variant=ComposerVariant.AGENT_APP,
                        save_strategy=ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,
                        agent_soul=soul,
                    )
                    ComposerConfigValidator.validate_draft_save_payload(payload)
                    self._authorize_knowledge(tenant_id=tenant_id, account_id=account_id, soul=soul)
                except (ValueError, TypeError, KeyError) as exc:
                    raise AgentCollaborationInvalidUpdateError(str(exc)) from exc
                if soul.model_dump(mode="json") != current:
                    lock_added_upload_file_references(
                        session=session, tenant_id=tenant_id, previous=current, current=soul.model_dump(mode="json")
                    )
                    draft.config_snapshot = soul
                    draft.updated_by = account_id
                    agent.updated_by = account_id
                    agent.active_config_is_published = False
                synchronize(doc, soul.model_dump(mode="json"))
            snapshot = encode(doc)
            draft.collaboration_snapshot = snapshot
            session.flush()
            state = asdict(read_composer_state(session, agent=agent))
            return {"snapshot": snapshot, "state": state}

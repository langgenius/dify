"""Write an edited standalone Agent over its draft and identity in one transaction."""

from collections.abc import Callable
from typing import override

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from extensions.storage.storage_type import StorageType
from models.agent import AgentConfigDraftType
from models.agent_config_entities import AgentSoulConfig
from models.model import App
from repositories.agent.agent_app_queries import lock_app_with_agent
from repositories.agent.agent_drafts import agent_soul_matches_active_config, save_agent_draft
from repositories.agent.agent_editing_state import agent_editing_token
from repositories.agent.agent_package_resources import SessionAgentPackageResourceRecords, load_package_soul_facts
from repositories.app.console_repository import ConsoleAppRepository
from services.agent.agent_app_contracts import AgentAppNameConflictError
from services.agent.package_soul import resolve_package_soul
from services.agent.package_store import AgentPackageResourceStore, AgentPackageSourceMissingError
from services.agent.roster_package_update import EditedAgent, EditedAgentStore
from services.entities.dsl_entities import DslImportWarning
from services.errors.app import DraftChangedError


class EditedAgentRepository(EditedAgentStore):
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        storage_type: StorageType,
        delete_blob: Callable[[str], None],
    ) -> None:
        self._session_factory = session_factory
        self._storage_type = storage_type
        self._delete_blob = delete_blob

    @override
    def save_edited_agent(
        self,
        *,
        tenant_id: str,
        app_id: str,
        account_id: str,
        kept_token: str,
        prepare: Callable[[AgentPackageResourceStore], EditedAgent],
    ) -> list[DslImportWarning]:
        try:
            with self._session_factory.begin() as session:
                # Files are stored before the first statement, so no transaction waits for the storage.
                edited = prepare(
                    SessionAgentPackageResourceRecords(
                        session, storage_type=self._storage_type, delete_blob=self._delete_blob
                    )
                )
                return self._write(
                    session,
                    edited,
                    tenant_id=tenant_id,
                    app_id=app_id,
                    account_id=account_id,
                    kept_token=kept_token,
                )
        except IntegrityError as exc:
            if "roster_unique_name" in str(exc):
                raise AgentAppNameConflictError from exc
            raise

    @staticmethod
    def _write(
        session: Session, edited: EditedAgent, *, tenant_id: str, app_id: str, account_id: str, kept_token: str
    ) -> list[DslImportWarning]:
        """Lock, compare the token, then write the draft and the identity. The caller commits."""
        found = session.scalar(select(App).where(App.tenant_id == tenant_id, App.id == app_id))
        app, agent = lock_app_with_agent(session, found) if found is not None else (None, None)
        if app is None or agent is None:
            raise AgentPackageSourceMissingError
        if agent_editing_token(session, agent=agent, app=app) != kept_token:
            raise DraftChangedError()
        soul, warnings = resolve_package_soul(
            package=edited.package,
            package_path="agent",
            facts=load_package_soul_facts(session, tenant_id=tenant_id, soul=edited.package.soul),
            previous=edited.previous,
            authorized_spaces=edited.authorized_spaces,
        )
        draft = save_agent_draft(
            session=session,
            tenant_id=tenant_id,
            agent=agent,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
            agent_soul=soul,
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
        if edited.identity:
            ConsoleAppRepository.stage_app_fields(app, agent, edited.identity, account_id=account_id, session=session)
        return [*edited.warnings, *warnings]

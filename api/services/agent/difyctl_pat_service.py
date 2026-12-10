"""Agent-bound managed PAT lifecycle for ``difyctl`` reverse-tunnel integration."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import session_factory
from core.helper.encrypter import encrypt_token
from libs.datetime_utils import naive_utc_now
from machinery.context import AccountRequestContext, RequestContext
from models.account import Account, AccountStatus, TenantAccountJoin
from models.agent import Agent, AgentStatus
from models.personal_access_token import PersonalAccessToken
from services.agent.errors import AgentArchivedError, AgentNotFoundError
from services.personal_access_token_service import (
    PersonalAccessTokenScopes,
    PersonalAccessTokenService,
)

logger = logging.getLogger(__name__)


class AgentDifyctlPatHealth(StrEnum):
    ACTIVE = "active"
    ACCESS_ISSUE = "access_issue"
    REVOKED = "revoked"


@dataclass(frozen=True, slots=True)
class AgentDifyctlPatStatus:
    """Masked Agent-level ``difyctl`` PAT status returned to Console callers."""

    enabled: bool
    status: AgentDifyctlPatHealth | None = None
    secret_last_four: str | None = None
    last_used_at: datetime | None = None
    is_owner: bool | None = None
    issuer_name: str | None = None


class AgentDifyctlPatService:
    """Issue, inspect, rotate, and revoke managed PATs bound to native Agents."""

    def __init__(
        self,
        *,
        session_maker: Callable[[], sessionmaker[Session]] | None = None,
        personal_access_tokens: Callable[[], PersonalAccessTokenService] | None = None,
    ) -> None:
        self._get_session_maker = session_maker or session_factory.get_session_maker
        if personal_access_tokens is None:
            from extensions.ext_application_services import application_services

            self._get_pat_service: Callable[[], PersonalAccessTokenService] = lambda: (
                application_services().personal_access_tokens
            )
        else:
            self._get_pat_service = personal_access_tokens

    def get_status(self, context: RequestContext, agent_id: str) -> AgentDifyctlPatStatus:
        """Return masked PAT status for an active Agent via a single local SQL lookup."""
        with self._get_session_maker()() as session:
            agent = self._load_active_agent(
                session,
                tenant_id=context.active_workspace_id,
                agent_id=agent_id,
                archived_error=AgentNotFoundError,
            )
            return self._read_status_in_session(session, agent=agent, viewer_account_id=context.account_id)

    def issue_or_rotate(self, context: RequestContext, agent_id: str) -> AgentDifyctlPatStatus:
        """Issue a dual-``none`` PAT for the current operator and atomically bind it to the Agent.

        Because ``PersonalAccessTokenService.create()`` commits its own transaction, the Agent
        binding executes in a dedicated ``FOR UPDATE`` transaction that also revokes any previous
        PAT atomically. If encryption or the bind transaction fails, the newly created PAT is
        compensated with ``PersonalAccessTokenService.revoke()``.
        """
        with self._get_session_maker()() as session:
            agent = self._load_active_agent(
                session,
                tenant_id=context.active_workspace_id,
                agent_id=agent_id,
            )
            agent_name = agent.name
            tenant_id = agent.tenant_id

        account_context = AccountRequestContext(
            request_id=context.request_id,
            trace_id=context.trace_id,
            account_id=context.account_id,
        )
        pat_service = self._get_pat_service()
        created = pat_service.create(
            account_context,
            name=f"Agent: {agent_name}"[:255],
            expiration_days=None,
            scopes=PersonalAccessTokenScopes(workspace_mode="none", resource_mode="none"),
        )
        if not created.secret:
            raise RuntimeError("PersonalAccessTokenService.create() did not return a secret.")

        try:
            encrypted = encrypt_token(tenant_id, created.secret)
            with self._get_session_maker().begin() as session:
                locked_agent = self._load_active_agent(
                    session,
                    tenant_id=context.active_workspace_id,
                    agent_id=agent_id,
                    for_update=True,
                )

                old_pat_id = locked_agent.difyctl_pat_id
                locked_agent.difyctl_pat_id = created.token.id
                locked_agent.difyctl_pat_encrypted = encrypted
                if old_pat_id and old_pat_id != created.token.id:
                    self._revoke_pat_in_session(session, old_pat_id)
                status = self._read_status_in_session(
                    session,
                    agent=locked_agent,
                    viewer_account_id=context.account_id,
                )
        except Exception:
            try:
                pat_service.revoke(account_context, token_id=created.token.id)
            except Exception:
                logger.warning(
                    "Failed to compensate newly issued difyctl PAT %s after bind failure for agent %s",
                    created.token.id,
                    agent_id,
                    exc_info=True,
                )
            raise

        return status

    def disable_and_revoke(self, context: RequestContext, agent_id: str) -> AgentDifyctlPatStatus:
        """Unbind the managed PAT and idempotently revoke it in one ``FOR UPDATE`` transaction."""
        with self._get_session_maker().begin() as session:
            locked_agent = self._load_active_agent(
                session,
                tenant_id=context.active_workspace_id,
                agent_id=agent_id,
                for_update=True,
            )

            old_pat_id = locked_agent.difyctl_pat_id
            locked_agent.difyctl_pat_id = None
            locked_agent.difyctl_pat_encrypted = None
            if old_pat_id:
                self._revoke_pat_in_session(session, old_pat_id)
        return AgentDifyctlPatStatus(enabled=False)

    @staticmethod
    def _load_active_agent(
        session: Session,
        *,
        tenant_id: str,
        agent_id: str,
        for_update: bool = False,
        archived_error: type[Exception] = AgentArchivedError,
    ) -> Agent:
        stmt = select(Agent).where(
            Agent.id == agent_id,
            Agent.tenant_id == tenant_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        agent = session.scalar(stmt)
        if agent is None:
            raise AgentNotFoundError()
        if agent.status != AgentStatus.ACTIVE:
            raise archived_error()
        return agent

    @staticmethod
    def _revoke_pat_in_session(session: Session, pat_id: str) -> None:
        session.execute(
            sa.update(PersonalAccessToken)
            .where(
                PersonalAccessToken.id == pat_id,
                PersonalAccessToken.revoked_at.is_(None),
            )
            .values(revoked_at=naive_utc_now())
        )

    @staticmethod
    def _read_status_in_session(
        session: Session,
        *,
        agent: Agent,
        viewer_account_id: str,
    ) -> AgentDifyctlPatStatus:
        if not agent.difyctl_pat_id:
            return AgentDifyctlPatStatus(enabled=False)

        row = session.execute(
            select(
                PersonalAccessToken.account_id,
                PersonalAccessToken.secret_last_four,
                PersonalAccessToken.last_used_at,
                PersonalAccessToken.revoked_at,
                Account.name.label("issuer_name"),
                Account.status.label("issuer_status"),
                TenantAccountJoin.id.label("membership_id"),
            )
            .outerjoin(Account, Account.id == PersonalAccessToken.account_id)
            .outerjoin(
                TenantAccountJoin,
                (TenantAccountJoin.account_id == PersonalAccessToken.account_id)
                & (TenantAccountJoin.tenant_id == agent.tenant_id),
            )
            .where(PersonalAccessToken.id == agent.difyctl_pat_id)
        ).one_or_none()

        if row is None:
            return AgentDifyctlPatStatus(
                enabled=True,
                status=AgentDifyctlPatHealth.REVOKED,
                secret_last_four=None,
                last_used_at=None,
                is_owner=False,
                issuer_name=None,
            )

        if row.revoked_at is not None:
            health = AgentDifyctlPatHealth.REVOKED
        elif row.issuer_status != AccountStatus.ACTIVE or row.membership_id is None:
            health = AgentDifyctlPatHealth.ACCESS_ISSUE
        else:
            health = AgentDifyctlPatHealth.ACTIVE

        return AgentDifyctlPatStatus(
            enabled=True,
            status=health,
            secret_last_four=row.secret_last_four,
            last_used_at=row.last_used_at,
            is_owner=row.account_id == viewer_account_id,
            issuer_name=row.issuer_name,
        )

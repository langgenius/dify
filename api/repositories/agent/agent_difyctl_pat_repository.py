"""Tenant-scoped SQLAlchemy persistence for Agent-bound ``difyctl`` PAT lifecycle."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import naive_utc_now
from models.account import Account, AccountStatus, TenantAccountJoin
from models.agent import Agent, AgentStatus
from models.personal_access_token import PersonalAccessToken
from services.agent.difyctl_pat_store import (
    ActiveDifyctlPatAgent,
    AgentDifyctlPatHealth,
    AgentDifyctlPatStatus,
    DifyctlPatAgentArchivedError,
    DifyctlPatAgentNotFoundError,
)


class AgentDifyctlPatRepository:
    """Persist Agent-bound ``difyctl`` PAT references and atomic PAT revocation."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        now: Callable[[], datetime] = naive_utc_now,
    ) -> None:
        """Retain the session factory and UTC clock without opening connections.

        Preconditions: ``session_factory`` yields fresh sessions; ``now`` returns naive UTC.
        Postconditions: no database I/O occurs during construction.
        """
        self._sessions = session_factory
        self._now = now

    def get_status(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        viewer_account_id: str,
    ) -> AgentDifyctlPatStatus:
        """Read masked PAT status for an active Agent via an unlocked read session.

        Preconditions: ``tenant_id``, ``agent_id``, and ``viewer_account_id`` are admitted IDs.
        Postconditions: returns a detached status snapshot and closes the session; raises
        ``DifyctlPatAgentNotFoundError`` when the Agent is absent or not active.
        """
        with self._sessions() as session:
            agent = self._load_active_agent(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                archived_error=DifyctlPatAgentNotFoundError,
            )
            return self._read_status_in_session(session, agent=agent, viewer_account_id=viewer_account_id)

    def get_active_agent(self, *, tenant_id: str, agent_id: str) -> ActiveDifyctlPatAgent:
        """Load the active Agent's tenant and name before issuing a new PAT.

        Preconditions: ``tenant_id`` and ``agent_id`` are admitted IDs.
        Postconditions: returns a detached ``ActiveDifyctlPatAgent`` and closes the session;
        raises ``DifyctlPatAgentNotFoundError`` if absent or ``DifyctlPatAgentArchivedError``
        if the Agent is not active.
        """
        with self._sessions() as session:
            agent = self._load_active_agent(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
            )
            return ActiveDifyctlPatAgent(tenant_id=agent.tenant_id, name=agent.name)

    def bind_pat(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        pat_id: str,
        encrypted_secret: str,
        viewer_account_id: str,
    ) -> AgentDifyctlPatStatus:
        """Bind a newly created PAT and atomically revoke any different prior PAT.

        Preconditions: ``pat_id`` exists in storage and ``encrypted_secret`` is ciphertext
        for ``tenant_id``.
        Postconditions: acquires a ``FOR UPDATE`` row lock on ``Agent``, updates its PAT
        columns, revokes any distinct previous PAT in the same transaction, commits, and
        returns the detached post-bind status. Raises ``DifyctlPatAgentNotFoundError`` or
        ``DifyctlPatAgentArchivedError`` without modifying database rows on failure.
        """
        with self._sessions.begin() as session:
            locked_agent = self._load_active_agent(
                session,
                tenant_id=tenant_id,
                agent_id=agent_id,
                for_update=True,
            )
            old_pat_id = locked_agent.difyctl_pat_id
            locked_agent.difyctl_pat_id = pat_id
            locked_agent.difyctl_pat_encrypted = encrypted_secret
            if old_pat_id and old_pat_id != pat_id:
                self._revoke_pat_in_session(session, old_pat_id)
            return self._read_status_in_session(
                session,
                agent=locked_agent,
                viewer_account_id=viewer_account_id,
            )

    def disable_and_revoke(self, *, tenant_id: str, agent_id: str) -> AgentDifyctlPatStatus:
        """Unbind the managed PAT and idempotently revoke it in one ``FOR UPDATE`` transaction.

        Preconditions: ``tenant_id`` and ``agent_id`` are admitted IDs.
        Postconditions: clears ``difyctl_pat_id`` and ``difyctl_pat_encrypted``, revokes any
        bound live PAT atomically, commits, and returns ``AgentDifyctlPatStatus(enabled=False)``.
        Raises ``DifyctlPatAgentNotFoundError`` or ``DifyctlPatAgentArchivedError`` if the
        Agent is absent or not active.
        """
        with self._sessions.begin() as session:
            locked_agent = self._load_active_agent(
                session,
                tenant_id=tenant_id,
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
        archived_error: type[Exception] = DifyctlPatAgentArchivedError,
    ) -> Agent:
        """Fetch an active tenant-owned Agent row, optionally acquiring a ``FOR UPDATE`` lock.

        Preconditions: ``session`` is an open SQLAlchemy session.
        Postconditions: returns the live ``Agent`` ORM row; raises
        ``DifyctlPatAgentNotFoundError`` if missing or ``archived_error`` if not active.
        """
        stmt = select(Agent).where(
            Agent.id == agent_id,
            Agent.tenant_id == tenant_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        agent = session.scalar(stmt)
        if agent is None:
            raise DifyctlPatAgentNotFoundError()
        if agent.status != AgentStatus.ACTIVE:
            raise archived_error()
        return agent

    def _revoke_pat_in_session(self, session: Session, pat_id: str) -> None:
        """Idempotently mark an active PAT revoked inside the caller's transaction.

        Preconditions: ``session`` has an active transaction and ``pat_id`` is non-empty.
        Postconditions: sets ``revoked_at`` when still null; already-revoked rows are untouched.
        """
        session.execute(
            sa.update(PersonalAccessToken)
            .where(
                PersonalAccessToken.id == pat_id,
                PersonalAccessToken.revoked_at.is_(None),
            )
            .values(revoked_at=self._now())
        )

    @staticmethod
    def _read_status_in_session(
        session: Session,
        *,
        agent: Agent,
        viewer_account_id: str,
    ) -> AgentDifyctlPatStatus:
        """Project masked PAT status and derived health for an Agent inside ``session``.

        Preconditions: ``agent`` is attached to ``session`` with current ``difyctl_pat_id``.
        Postconditions: performs at most one read query without mutating state and returns a
        detached ``AgentDifyctlPatStatus``.
        """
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

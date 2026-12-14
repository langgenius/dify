"""Detached contracts and framework-neutral errors for Agent-bound ``difyctl`` PATs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class DifyctlPatAgentNotFoundError(Exception):
    """The target Agent is absent from the admitted workspace (or archived on status reads)."""


class DifyctlPatAgentArchivedError(Exception):
    """An archived Agent cannot have its managed ``difyctl`` PAT created, rotated, or revoked."""


class AgentDifyctlPatHealth(StrEnum):
    """Derived health of a bound managed ``difyctl`` PAT."""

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


@dataclass(frozen=True, slots=True)
class ActiveDifyctlPatAgent:
    """Detached identity and display name for an active Agent before PAT issuance."""

    tenant_id: str
    name: str


class AgentDifyctlPatStore(Protocol):
    """Tenant-scoped persistence for Agent-bound ``difyctl`` PAT status and atomic binding."""

    def get_status(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        viewer_account_id: str,
    ) -> AgentDifyctlPatStatus:
        """Read masked PAT status for an active Agent.

        Preconditions: ``tenant_id``, ``agent_id``, and ``viewer_account_id`` belong to
        an admitted workspace request.
        Postconditions: returns a detached status snapshot without mutating storage;
        raises ``DifyctlPatAgentNotFoundError`` when the Agent is absent or archived.
        """
        ...

    def get_active_agent(self, *, tenant_id: str, agent_id: str) -> ActiveDifyctlPatAgent:
        """Load the active Agent's tenant and name outside any write transaction.

        Preconditions: ``tenant_id`` and ``agent_id`` identify the target workspace and Agent.
        Postconditions: returns a detached ``ActiveDifyctlPatAgent`` without holding a database
        session; raises ``DifyctlPatAgentNotFoundError`` if absent and
        ``DifyctlPatAgentArchivedError`` if archived.
        """
        ...

    def bind_pat(
        self,
        *,
        tenant_id: str,
        agent_id: str,
        pat_id: str,
        encrypted_secret: str,
        viewer_account_id: str,
    ) -> AgentDifyctlPatStatus:
        """Lock the active Agent, bind a newly issued PAT, and atomically revoke any prior PAT.

        Preconditions: ``pat_id`` exists and ``encrypted_secret`` is ciphertext encrypted for
        ``tenant_id``.
        Postconditions: commits the updated binding and any prior-PAT revocation in one
        ``FOR UPDATE`` transaction and returns the detached post-bind status; raises
        ``DifyctlPatAgentNotFoundError`` if missing or ``DifyctlPatAgentArchivedError`` if
        archived without mutating database state.
        """
        ...

    def disable_and_revoke(self, *, tenant_id: str, agent_id: str) -> AgentDifyctlPatStatus:
        """Lock the active Agent, clear its PAT columns, and idempotently revoke the prior PAT.

        Preconditions: ``tenant_id`` and ``agent_id`` identify the target workspace and Agent.
        Postconditions: commits in one ``FOR UPDATE`` transaction and returns
        ``AgentDifyctlPatStatus(enabled=False)``; raises ``DifyctlPatAgentNotFoundError`` if
        missing or ``DifyctlPatAgentArchivedError`` if archived.
        """
        ...

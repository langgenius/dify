"""Agent-bound managed PAT lifecycle for ``difyctl`` reverse-tunnel integration."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from machinery.context import AccountRequestContext, RequestContext
from services.agent.difyctl_pat_store import (
    AgentDifyctlPatHealth,
    AgentDifyctlPatStatus,
    AgentDifyctlPatStore,
)
from services.personal_access_token_service import (
    PersonalAccessTokenCreateResult,
    PersonalAccessTokenScopes,
)

logger = logging.getLogger(__name__)

__all__ = [
    "AgentDifyctlPatHealth",
    "AgentDifyctlPatService",
    "AgentDifyctlPatStatus",
    "PersonalAccessTokenIssuer",
]


class PersonalAccessTokenIssuer(Protocol):
    """Narrow PAT issuance and revocation capability consumed by ``AgentDifyctlPatService``."""

    def create(
        self,
        context: AccountRequestContext,
        *,
        name: str,
        expiration_days: int | None,
        scopes: PersonalAccessTokenScopes,
    ) -> PersonalAccessTokenCreateResult:
        """Mint a PAT in its own transaction and return its summary and one-time secret."""
        ...

    def revoke(self, context: AccountRequestContext, *, token_id: str) -> None:
        """Revoke a previously minted PAT during bind-failure compensation."""
        ...


class AgentDifyctlPatService:
    """Issue, inspect, rotate, and revoke managed PATs bound to native Agents."""

    def __init__(
        self,
        *,
        store: AgentDifyctlPatStore,
        personal_access_tokens: PersonalAccessTokenIssuer,
        encrypt_token: Callable[[str, str], str],
    ) -> None:
        """Store injected persistence, PAT issuance, and token encryption capabilities.

        Preconditions: ``store`` enforces tenant scoping and ``FOR UPDATE`` atomicity;
        ``encrypt_token(tenant_id, plaintext)`` encrypts a PAT secret for ``tenant_id``.
        Postconditions: no I/O occurs during construction.
        """
        self._store = store
        self._personal_access_tokens = personal_access_tokens
        self._encrypt_token = encrypt_token

    def get_status(self, context: RequestContext, agent_id: str) -> AgentDifyctlPatStatus:
        """Return masked PAT status for an active Agent in the admitted workspace.

        Preconditions: ``context`` carries the admitted account and workspace IDs.
        Postconditions: returns a detached status snapshot without mutating state;
        propagates ``DifyctlPatAgentNotFoundError`` if the Agent is missing or archived.
        """
        return self._store.get_status(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
            viewer_account_id=context.account_id,
        )

    def issue_or_rotate(self, context: RequestContext, agent_id: str) -> AgentDifyctlPatStatus:
        """Issue a dual-``none`` PAT for the current operator and atomically bind it to the Agent.

        Preconditions: ``context`` carries an admitted operator in the Agent's workspace.
        Postconditions: because ``PersonalAccessTokenIssuer.create()`` commits its own
        transaction, the Agent binding executes in a dedicated ``FOR UPDATE`` store
        transaction that also revokes any previous PAT atomically. If encryption or binding
        fails, the newly created PAT is compensated via ``PersonalAccessTokenIssuer.revoke()``
        before re-raising the original error.
        """
        agent = self._store.get_active_agent(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
        )
        account_context = AccountRequestContext(
            request_id=context.request_id,
            trace_id=context.trace_id,
            account_id=context.account_id,
        )
        created = self._personal_access_tokens.create(
            account_context,
            name=f"Agent: {agent.name}"[:255],
            expiration_days=None,
            scopes=PersonalAccessTokenScopes(workspace_mode="none", resource_mode="none"),
        )
        if not created.secret:
            raise RuntimeError("PersonalAccessTokenService.create() did not return a secret.")

        try:
            encrypted = self._encrypt_token(agent.tenant_id, created.secret)
            status = self._store.bind_pat(
                tenant_id=context.active_workspace_id,
                agent_id=agent_id,
                pat_id=created.token.id,
                encrypted_secret=encrypted,
                viewer_account_id=context.account_id,
            )
        except Exception:
            try:
                self._personal_access_tokens.revoke(account_context, token_id=created.token.id)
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
        """Unbind the managed PAT and idempotently revoke it in one ``FOR UPDATE`` transaction.

        Preconditions: ``context`` carries an admitted operator in the Agent's workspace.
        Postconditions: clears the Agent's bound PAT, revokes it if still active, and returns
        ``AgentDifyctlPatStatus(enabled=False)``.
        """
        return self._store.disable_and_revoke(
            tenant_id=context.active_workspace_id,
            agent_id=agent_id,
        )

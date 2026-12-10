"""Personal agents reading Agent Knowledge Bases as the signed-in member.

Agents sign in through the platform's authorization server or use a personal token. Every bearer is
a ``dfok_`` row in ``oauth_access_tokens`` linked to one connection (``OAuthGrant``): one account,
one workspace, the knowledge bases chosen for it. Effective access is re-evaluated on every
request: account, membership, the workspace switch, the knowledge bases' own switches and the
member's current permissions.

``KnowledgeAgentAccessService`` is the facade the MCP endpoint uses; the console reaches the connection
and consent modules through its own use cases. The work lives in:

- ``services.authorization_server``: clients, consent, codes, the token endpoint, grants and tokens;
- ``profile``: what the authorization server needs to know about the knowledge endpoint;
- ``authentication``: bearer authentication for the MCP endpoint;
- ``grants``: connection management for the Console;
- ``policy``: what a connection may reach right now.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from sqlalchemy.orm import Session, sessionmaker

from services.authorization_server.contracts import AuthorizationRedis, Clock, utcnow
from services.knowledge_agent.authentication import KnowledgeAgentBearerAuthentication
from services.knowledge_agent.contracts import (
    AUDIT_GRANT_CREATED,
    AUDIT_GRANT_REVOKED,
    KnowledgeAgentAuthFailure,
    KnowledgeAgentPrincipal,
    KnowledgeAgentSpacePort,
)
from services.knowledge_agent.grants import TOKEN_HINT_LENGTH
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy

__all__ = [
    "AUDIT_GRANT_CREATED",
    "AUDIT_GRANT_REVOKED",
    "TOKEN_HINT_LENGTH",
    "KnowledgeAgentAccessService",
    "KnowledgeAgentAuthFailure",
    "KnowledgeAgentPrincipal",
    "KnowledgeAgentSpacePort",
]


class KnowledgeAgentAccessService:
    """One entry point over the knowledge-agent modules; it wires them and holds no logic of its own."""

    def __init__(
        self,
        *,
        session_maker: sessionmaker[Session],
        bearer_session: Callable[[], Session],
        redis_client: AuthorizationRedis,
        policy: KnowledgeAgentAccessPolicy,
        clock: Clock = utcnow,
    ) -> None:
        self._policy = policy
        self._authentication = KnowledgeAgentBearerAuthentication(
            session_maker=session_maker,
            bearer_session=bearer_session,
            redis_client=redis_client,
            policy=policy,
            clock=clock,
        )

    def authenticate(self, token: str) -> KnowledgeAgentPrincipal | KnowledgeAgentAuthFailure:
        """The connection a ``dfok_`` bearer stands for, or the status and code to refuse it with."""
        return self._authentication.authenticate(token)

    def knowledge_bases_for(
        self, principal: KnowledgeAgentPrincipal, *, among: Iterable[str] | None = None
    ) -> set[str]:
        """Bases this connection may use now: chosen, readable by the member, not blocked.

        ``among`` limits the check to those ids, for a tool that reads a single knowledge base.
        """
        return self._policy.knowledge_bases_for(principal, among=among)

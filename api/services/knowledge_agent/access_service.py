"""Personal agents reading Agent Knowledge Bases as the signed-in member.

Agents sign in through the platform's authorization server or use a personal token. Every bearer is
a row in ``oauth_access_tokens`` linked to one connection (``OAuthGrant``): one account, one
workspace, the knowledge bases chosen for it. Effective access is re-evaluated on every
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

from collections.abc import Iterable

from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import utc_now
from services.authorization_server.contracts import BearerVerifier, Clock
from services.knowledge_agent.authentication import KnowledgeAgentBearerAuthentication
from services.knowledge_agent.contracts import (
    AUDIT_GRANT_CREATED,
    AUDIT_GRANT_REVOKED,
    KnowledgeAgentAuthFailure,
    KnowledgeAgentPrincipal,
    KnowledgeAgentSpacePort,
)
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy

__all__ = [
    "AUDIT_GRANT_CREATED",
    "AUDIT_GRANT_REVOKED",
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
        verifier: BearerVerifier,
        policy: KnowledgeAgentAccessPolicy,
        clock: Clock = utc_now,
    ) -> None:
        self._policy = policy
        self._authentication = KnowledgeAgentBearerAuthentication(
            session_maker=session_maker, verifier=verifier, clock=clock
        )

    def authenticate(self, token: str) -> KnowledgeAgentPrincipal | KnowledgeAgentAuthFailure:
        """The connection a grant-bound bearer stands for, or the status and code to refuse it with."""
        return self._authentication.authenticate(token)

    def knowledge_bases_for(
        self, principal: KnowledgeAgentPrincipal, *, among: Iterable[str] | None = None
    ) -> set[str]:
        """Bases this connection may use now: chosen, readable by the member, not blocked.

        ``among`` limits the check to those ids, for a tool that reads a single knowledge base.
        """
        return self._policy.knowledge_bases_for(principal, among=among)

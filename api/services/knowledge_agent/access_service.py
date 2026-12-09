"""Personal agents reading Agent Knowledge Bases as the signed-in member.

The platform is its own OAuth 2.1 authorization server for MCP clients (PKCE S256, client ID
metadata documents and dynamic registration, resource-bound tokens) and also mints personal
tokens. Every bearer is a ``dfok_`` row in ``oauth_access_tokens`` linked to one connection
(``OAuthGrant``): one account, one workspace, the knowledge bases chosen for it. Effective
access is re-evaluated on every request: account, membership, the workspace switch, the
knowledge bases' own switches and the member's current permissions.

``KnowledgeAgentAccessService`` is the facade the MCP endpoints use; the console reaches the connection
and consent modules through its own use cases. The work lives in:

- ``services.authorization_server``: clients, consent, codes, the token endpoint, grants and tokens;
- ``profile``: what the authorization server needs to know about the knowledge endpoint;
- ``authentication``: bearer authentication for the MCP endpoint;
- ``grants``: connection management for the Console;
- ``policy``: what a connection may reach right now.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from services.authorization_server import authorization
from services.authorization_server.contracts import (
    AuthorizationRedis,
    AuthorizationServerSettings,
    AuthorizationUrls,
    ClientMetadataFetcher,
    Clock,
    utcnow,
)
from services.knowledge_agent.authentication import KnowledgeAgentBearerAuthentication
from services.knowledge_agent.components import build_knowledge_agent_components
from services.knowledge_agent.contracts import (
    AUDIT_GRANT_CREATED,
    AUDIT_GRANT_REVOKED,
    KnowledgeAgentAuthFailure,
    KnowledgeAgentPrincipal,
    KnowledgeAgentSpacePort,
)
from services.knowledge_agent.grants import TOKEN_HINT_LENGTH
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE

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
        settings: AuthorizationServerSettings,
        session_maker: sessionmaker[Session],
        bearer_session: Callable[[], Session],
        redis_client: AuthorizationRedis,
        spaces: KnowledgeAgentSpacePort,
        fetch_client_metadata: ClientMetadataFetcher | None,
        enabled: Callable[[], bool],
        clock: Clock = utcnow,
    ) -> None:
        components = build_knowledge_agent_components(
            settings=settings,
            session_maker=session_maker,
            redis_client=redis_client,
            spaces=spaces,
            fetch_client_metadata=fetch_client_metadata,
            enabled=enabled,
            clock=clock,
        )
        self._policy = components.policy
        self._clients = components.clients
        self._authorization = components.authorization
        self._authentication = KnowledgeAgentBearerAuthentication(
            session_maker=session_maker,
            bearer_session=bearer_session,
            redis_client=redis_client,
            policy=self._policy,
            clock=clock,
        )

    # -- Discovery ----------------------------------------------------------------------------

    @staticmethod
    def protected_resource_metadata(urls: AuthorizationUrls) -> dict[str, Any]:
        """RFC 9728 metadata for the knowledge MCP endpoint."""
        return authorization.protected_resource_metadata(KNOWLEDGE_RESOURCE, urls)

    @staticmethod
    def authorization_server_metadata(urls: AuthorizationUrls, settings: AuthorizationServerSettings) -> dict[str, Any]:
        """RFC 8414 metadata: PKCE S256 only, public clients, metadata documents and, if enabled, registration."""
        return authorization.authorization_server_metadata(KNOWLEDGE_RESOURCE, urls, settings)

    def require_enabled(self) -> None:
        """Raise the 404 access error when this deployment does not offer agent connections."""
        self._policy.require_enabled()

    # -- OAuth clients and the authorization server ---------------------------------------------

    def register_client(self, body: dict[str, Any], *, ip_address: str | None) -> dict[str, Any]:
        """Dynamic client registration (RFC 7591), rate limited per caller address and deployment-wide."""
        return self._clients.register(body, ip_address=ip_address)

    def exchange_token(self, form: dict[str, Any], urls: AuthorizationUrls) -> dict[str, Any]:
        """The token endpoint: authorization-code redemption and refresh-token rotation."""
        return self._authorization.exchange_token(form, urls)

    def revoke_token(self, form: dict[str, Any]) -> None:
        """RFC 7009: revoking any token of a connection ends the connection; unknown tokens are fine."""
        self._authorization.revoke_token(form)

    # -- Bearer authentication (MCP) --------------------------------------------------------------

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

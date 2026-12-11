"""Bearer authentication for the knowledge MCP endpoint.

The shared verifier admits only a bearer whose grant is for this server, while the server is
enabled. That is not enough: the connection, the member and the workspace switch are all
re-checked on every request, and so is the bearer itself.

The re-check costs two statements per request (one join, then the connection's knowledge bases)
on top of the verifier's own lookup. None of it is cached: revocation, membership and switch
changes take effect on the next request.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from libs.hashing import sha256_hex
from services.authorization_server.contracts import BearerVerifier, Clock, InvalidToken
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal, KnowledgeConnections
from services.knowledge_agent.errors import AgentAccessDisabledError, InvalidBearerError
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE

_TOUCH_INTERVAL = timedelta(minutes=5)


class KnowledgeAgentBearerAuthentication:
    """Turns a grant-bound bearer into the connection it stands for, or refuses it."""

    def __init__(
        self,
        *,
        verifier: BearerVerifier,
        connections: KnowledgeConnections,
        clock: Clock,
    ) -> None:
        self._verifier = verifier
        self._connections = connections
        self._now = clock

    def authenticate(self, token: str) -> KnowledgeAgentPrincipal:
        """Verify the bearer and re-check its connection; also records the connection's last use.

        Raises ``InvalidBearerError`` for a bearer that stands for no live connection of an active
        member, and ``AgentAccessDisabledError`` while the workspace has agent access turned off.
        """
        token_hash = sha256_hex(token)
        try:
            bearer = self._verifier.verify(token, resource=KNOWLEDGE_RESOURCE.path)
        except InvalidToken as error:
            raise InvalidBearerError() from error
        now = self._now()
        found = self._connections.bearer(bearer.token_id, now=now)
        if found is None:
            raise InvalidBearerError()
        # Read again here: a rotation since the lookup leaves the row holding another bearer (none once it is revoked).
        if found.token_hash is None or not secrets.compare_digest(found.token_hash, token_hash):
            raise InvalidBearerError()
        if not found.grant_live:
            raise InvalidBearerError()
        if not found.account_active:
            raise InvalidBearerError()
        if not found.member or found.tenant_id is None:
            raise InvalidBearerError()
        if not found.workspace_enabled:
            raise AgentAccessDisabledError()
        if found.last_used_at is None or now - found.last_used_at > _TOUCH_INTERVAL:
            self._connections.touch(
                grant_id=found.grant_id, token_id=bearer.token_id, now=now, stale_before=now - _TOUCH_INTERVAL
            )
        return KnowledgeAgentPrincipal(
            account_id=found.account_id,
            tenant_id=found.tenant_id,
            grant_id=found.grant_id,
            token_id=bearer.token_id,
            kind=found.kind,
            client_name=found.client_name,
            control_space_ids=found.control_space_ids,
        )

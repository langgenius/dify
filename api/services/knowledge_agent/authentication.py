"""Bearer authentication for the knowledge MCP endpoint.

The shared verifier admits only a bearer whose grant is for this server. That is not enough: the
connection, the member, the deployment switch and the workspace switch are all re-checked on every
request, and so is the bearer itself.

The re-check costs two statements per request (one join, then the connection's knowledge bases)
on top of the verifier's own lookup. None of it is cached: revocation, membership and switch
changes take effect on the next request.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from libs.rate_limit import enforce_bearer_rate_limit
from models.account import Account, AccountStatus, TenantAccountJoin
from models.knowledge_agent import KnowledgeAgentGrantSpace, KnowledgeAgentWorkspaceSetting
from models.oauth import OAuthAccessToken, OAuthClient, OAuthGrant
from services.authorization_server.contracts import BearerVerifier, Clock, InvalidToken, aware, sha256_hex
from services.knowledge_agent.contracts import KnowledgeAgentAuthFailure, KnowledgeAgentPrincipal
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE

_TOUCH_INTERVAL = timedelta(minutes=5)


class KnowledgeAgentBearerAuthentication:
    """Turns a grant-bound bearer into the connection it stands for, or the reason it is refused."""

    def __init__(
        self,
        *,
        session_maker: sessionmaker[Session],
        verifier: BearerVerifier,
        policy: KnowledgeAgentAccessPolicy,
        clock: Clock,
    ) -> None:
        self._sessions = session_maker
        self._verifier = verifier
        self._policy = policy
        self._now = clock

    def authenticate(self, token: str) -> KnowledgeAgentPrincipal | KnowledgeAgentAuthFailure:
        """Verify the bearer and re-check its connection; also records the connection's last use."""
        invalid = KnowledgeAgentAuthFailure(401, "invalid_token")
        enforce_bearer_rate_limit(sha256_hex(token))
        try:
            bearer = self._verifier.verify(token, resource=KNOWLEDGE_RESOURCE.path)
        except InvalidToken:
            return invalid
        now = self._now()
        with self._sessions.begin() as session:
            # One statement for everything that decides the request: the bearer row, its
            # connection, the member's account and membership, the workspace switch and the
            # client's name. Nothing here is cached, so a change applies to the next request.
            found = session.execute(
                sa.select(
                    OAuthAccessToken,
                    OAuthGrant,
                    Account.status,
                    TenantAccountJoin.id,
                    KnowledgeAgentWorkspaceSetting.enabled,
                    OAuthClient.name,
                )
                .join(OAuthGrant, OAuthGrant.id == OAuthAccessToken.grant_id)
                .outerjoin(Account, Account.id == OAuthGrant.account_id)
                .outerjoin(
                    TenantAccountJoin,
                    sa.and_(
                        TenantAccountJoin.tenant_id == OAuthGrant.tenant_id,
                        TenantAccountJoin.account_id == OAuthGrant.account_id,
                    ),
                )
                .outerjoin(
                    KnowledgeAgentWorkspaceSetting,
                    KnowledgeAgentWorkspaceSetting.tenant_id == OAuthGrant.tenant_id,
                )
                .outerjoin(OAuthClient, OAuthClient.id == OAuthGrant.client_ref)
                .where(OAuthAccessToken.id == bearer.token_id)
                .limit(1)
            ).first()
            if found is None:
                return invalid
            row, grant, account_status, membership_id, workspace_enabled, registered_name = found
            if (
                # Read again here: a rotation since the lookup leaves the row holding another
                # bearer (none once it is revoked).
                row.token_hash is None
                or not secrets.compare_digest(row.token_hash, sha256_hex(token))
                or grant.revoked_at is not None
                or (grant.expires_at is not None and aware(grant.expires_at) <= now)
                or account_status != AccountStatus.ACTIVE
                or membership_id is None
            ):
                return invalid
            if not self._policy.deployment_enabled():
                return KnowledgeAgentAuthFailure(404, "agent_access_unavailable")
            # A workspace without a settings row allows agents.
            if workspace_enabled is not None and not workspace_enabled:
                return KnowledgeAgentAuthFailure(403, "agent_access_disabled")
            last_used = aware(grant.last_used_at)
            if last_used is None or now - last_used > _TOUCH_INTERVAL:
                grant.last_used_at = now
                row.last_used_at = now
            client_name = registered_name or grant.name
            space_ids = tuple(
                session.scalars(
                    sa.select(KnowledgeAgentGrantSpace.control_space_id).where(
                        KnowledgeAgentGrantSpace.grant_id == grant.id
                    )
                ).all()
            )
            return KnowledgeAgentPrincipal(
                account_id=grant.account_id,
                tenant_id=grant.tenant_id,
                grant_id=grant.id,
                token_id=bearer.token_id,
                kind=grant.kind,
                client_name=client_name,
                control_space_ids=space_ids,
            )

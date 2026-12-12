"""Knowledge connections: grantless bearers and grant ownership."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account, AccountStatus, Tenant
from models.oauth import OAuthAccessToken, OAuthGrant
from repositories.knowledge_agent.connection_repository import SQLAlchemyKnowledgeAgentConnectionRepository
from services.authorization_server.contracts import GrantKind
from services.knowledge_agent.contracts import GrantOwnership
from services.knowledge_agent.profile import KNOWLEDGE_ORIGINAL_PATH, KNOWLEDGE_RESOURCE

NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)


@dataclass
class Seeded:
    repository: SQLAlchemyKnowledgeAgentConnectionRepository
    sessions: sessionmaker[Session]
    account_id: str
    tenant_id: str
    grant_id: str
    token_id: str


def _add_grant(
    sessions: sessionmaker[Session],
    *,
    account_id: str,
    tenant_id: str,
    resource: str = KNOWLEDGE_RESOURCE.path,
    expires_at: datetime | None = None,
) -> tuple[str, str]:
    with sessions.begin() as session:
        grant = OAuthGrant(
            tenant_id=tenant_id,
            account_id=account_id,
            resource=resource,
            kind=GrantKind.PERSONAL,
            name="Laptop",
            scope="knowledge:read",
            expires_at=expires_at,
        )
        session.add(grant)
        session.flush()
        token = OAuthAccessToken(
            subject_email="mia@example.com",
            client_id="knowledge-agent",
            device_label=f"Laptop · {grant.id}",
            prefix="dfoa_",
            expires_at=NOW + timedelta(days=1),
            subject_issuer="dify:account",
            account_id=account_id,
            token_hash=f"hash-{grant.id}",
            grant_id=grant.id,
        )
        session.add(token)
        session.flush()
        return grant.id, token.id


@pytest.fixture
def seeded(sqlite_session_factory: sessionmaker[Session]) -> Seeded:
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Acme")
        account = Account(name="Mia", email="mia@example.com", status=AccountStatus.ACTIVE)
        session.add_all([tenant, account])
        session.flush()
        account_id, tenant_id = account.id, tenant.id
    grant_id, token_id = _add_grant(sqlite_session_factory, account_id=account_id, tenant_id=tenant_id)
    return Seeded(
        repository=SQLAlchemyKnowledgeAgentConnectionRepository(session_factory=sqlite_session_factory),
        sessions=sqlite_session_factory,
        account_id=account_id,
        tenant_id=tenant_id,
        grant_id=grant_id,
        token_id=token_id,
    )


def test_bearer_of_a_token_without_a_grant_is_none(seeded: Seeded) -> None:
    with seeded.sessions.begin() as session:
        session.execute(sa.update(OAuthAccessToken).values(grant_id=None))
    assert seeded.repository.bearer(seeded.token_id, now=NOW) is None
    assert seeded.repository.bearer("unknown", now=NOW) is None


def test_ownership_sees_unrevoked_grants_of_this_resource_and_workspace_only(seeded: Seeded) -> None:
    repository = seeded.repository
    assert repository.ownership(tenant_id=seeded.tenant_id, grant_id=seeded.grant_id, now=NOW) == GrantOwnership(
        account_id=seeded.account_id, live=True
    )
    assert repository.ownership(tenant_id="other", grant_id=seeded.grant_id, now=NOW) is None
    legacy, _ = _add_grant(
        seeded.sessions, account_id=seeded.account_id, tenant_id=seeded.tenant_id, resource=KNOWLEDGE_ORIGINAL_PATH
    )
    assert repository.ownership(tenant_id=seeded.tenant_id, grant_id=legacy, now=NOW) is not None
    openapi, _ = _add_grant(
        seeded.sessions, account_id=seeded.account_id, tenant_id=seeded.tenant_id, resource="/openapi/v1/mcp"
    )
    assert repository.ownership(tenant_id=seeded.tenant_id, grant_id=openapi, now=NOW) is None
    expired, _ = _add_grant(seeded.sessions, account_id=seeded.account_id, tenant_id=seeded.tenant_id, expires_at=NOW)
    assert repository.ownership(tenant_id=seeded.tenant_id, grant_id=expired, now=NOW) == GrantOwnership(
        account_id=seeded.account_id, live=False
    )
    with seeded.sessions.begin() as session:
        session.execute(sa.update(OAuthGrant).where(OAuthGrant.id == seeded.grant_id).values(revoked_at=NOW))
    assert repository.ownership(tenant_id=seeded.tenant_id, grant_id=seeded.grant_id, now=NOW) is None

"""Knowledge connections: bearer facts, the conditional last-use touch, chosen knowledge bases and the switch."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.knowledge_agent import KnowledgeAgentWorkspaceSetting
from models.oauth import OAuthAccessToken, OAuthGrant
from repositories.knowledge_agent.connection_repository import SQLAlchemyKnowledgeAgentConnectionRepository
from services.authorization_server.contracts import GrantKind
from services.knowledge_agent.contracts import GrantOwnership
from services.knowledge_agent.profile import KNOWLEDGE_ORIGINAL_PATH, KNOWLEDGE_RESOURCE

NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)
STALE_BEFORE = NOW - timedelta(minutes=5)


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
    last_used_at: datetime | None = None,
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
        grant.last_used_at = last_used_at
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
        session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.NORMAL))
        account_id, tenant_id = account.id, tenant.id
    grant_id, token_id = _add_grant(sqlite_session_factory, account_id=account_id, tenant_id=tenant_id)
    return Seeded(
        repository=SQLAlchemyKnowledgeAgentConnectionRepository(
            session_factory=sqlite_session_factory, resource=KNOWLEDGE_RESOURCE
        ),
        sessions=sqlite_session_factory,
        account_id=account_id,
        tenant_id=tenant_id,
        grant_id=grant_id,
        token_id=token_id,
    )


def _last_used(seeded: Seeded) -> tuple[datetime | None, datetime | None]:
    with seeded.sessions() as session:
        grant = session.scalar(sa.select(OAuthGrant.last_used_at).where(OAuthGrant.id == seeded.grant_id))
        token = session.scalar(sa.select(OAuthAccessToken.last_used_at).where(OAuthAccessToken.id == seeded.token_id))
    return grant, token


def test_bearer_reads_every_fact_of_the_connection(seeded: Seeded) -> None:
    seeded.repository.add_spaces(grant_id=seeded.grant_id, tenant_id=seeded.tenant_id, space_ids=["kb-1", "kb-2"])
    found = seeded.repository.bearer(seeded.token_id, now=NOW)
    assert found is not None
    assert (found.token_hash, found.grant_id, found.account_id, found.tenant_id) == (
        f"hash-{seeded.grant_id}",
        seeded.grant_id,
        seeded.account_id,
        seeded.tenant_id,
    )
    assert (found.grant_live, found.account_active, found.member, found.workspace_enabled) == (True, True, True, True)
    assert found.client_name == "Laptop"
    assert found.last_used_at is None
    assert sorted(found.control_space_ids) == ["kb-1", "kb-2"]


def test_bearer_reports_an_expired_grant_a_former_member_and_a_switched_off_workspace(seeded: Seeded) -> None:
    with seeded.sessions.begin() as session:
        session.execute(sa.update(OAuthGrant).values(expires_at=NOW))
        session.execute(sa.delete(TenantAccountJoin))
        session.add(KnowledgeAgentWorkspaceSetting(tenant_id=seeded.tenant_id, enabled=False))
    found = seeded.repository.bearer(seeded.token_id, now=NOW)
    assert found is not None
    assert (found.grant_live, found.member, found.workspace_enabled) == (False, False, False)


def test_bearer_of_a_token_without_a_grant_is_none(seeded: Seeded) -> None:
    with seeded.sessions.begin() as session:
        session.execute(sa.update(OAuthAccessToken).values(grant_id=None))
    assert seeded.repository.bearer(seeded.token_id, now=NOW) is None
    assert seeded.repository.bearer("unknown", now=NOW) is None


@pytest.mark.parametrize(
    ("last_used_at", "touched"),
    [
        pytest.param(None, True, id="never-used"),
        pytest.param(STALE_BEFORE - timedelta(seconds=1), True, id="stale"),
        pytest.param(STALE_BEFORE, False, id="just-recorded"),
    ],
)
def test_touch_records_a_use_only_when_the_last_one_is_stale(
    seeded: Seeded, last_used_at: datetime | None, touched: bool
) -> None:
    with seeded.sessions.begin() as session:
        session.execute(sa.update(OAuthGrant).values(last_used_at=last_used_at))
    seeded.repository.touch(grant_id=seeded.grant_id, token_id=seeded.token_id, now=NOW, stale_before=STALE_BEFORE)
    grant_used, token_used = _last_used(seeded)
    if touched:
        assert (grant_used, token_used) == (NOW.replace(tzinfo=None), NOW.replace(tzinfo=None))
    else:
        assert token_used is None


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


def test_replace_spaces_writes_only_to_the_owners_live_grant(seeded: Seeded) -> None:
    repository = seeded.repository
    repository.add_spaces(grant_id=seeded.grant_id, tenant_id=seeded.tenant_id, space_ids=["kb-1"])

    stranger = repository.replace_spaces(
        tenant_id=seeded.tenant_id, grant_id=seeded.grant_id, account_id="stranger", space_ids=["kb-9"], now=NOW
    )
    assert stranger == GrantOwnership(account_id=seeded.account_id, live=True)
    assert repository.spaces_by_grant([seeded.grant_id]) == {seeded.grant_id: ("kb-1",)}

    repository.replace_spaces(
        tenant_id=seeded.tenant_id, grant_id=seeded.grant_id, account_id=seeded.account_id, space_ids=["kb-2"], now=NOW
    )
    assert repository.spaces_by_grant([seeded.grant_id]) == {seeded.grant_id: ("kb-2",)}

    with seeded.sessions.begin() as session:
        session.execute(sa.update(OAuthGrant).values(expires_at=NOW + timedelta(days=1)))
    expired = repository.replace_spaces(
        tenant_id=seeded.tenant_id,
        grant_id=seeded.grant_id,
        account_id=seeded.account_id,
        space_ids=["kb-3"],
        now=NOW + timedelta(days=2),
    )
    assert expired == GrantOwnership(account_id=seeded.account_id, live=False)
    assert repository.spaces_by_grant([seeded.grant_id]) == {seeded.grant_id: ("kb-2",)}


def test_the_workspace_switch_defaults_on_and_remembers_who_changed_it(seeded: Seeded) -> None:
    repository = seeded.repository
    assert repository.enabled(seeded.tenant_id) is True
    repository.set(tenant_id=seeded.tenant_id, enabled=False, account_id=seeded.account_id)
    assert repository.enabled(seeded.tenant_id) is False
    repository.set(tenant_id=seeded.tenant_id, enabled=True, account_id=seeded.account_id)
    assert repository.enabled(seeded.tenant_id) is True
    with seeded.sessions() as session:
        setting = session.get(KnowledgeAgentWorkspaceSetting, seeded.tenant_id)
        assert setting is not None
        assert setting.updated_by_account_id == seeded.account_id

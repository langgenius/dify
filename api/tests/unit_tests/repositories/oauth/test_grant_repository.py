"""Grants with their bearer row and refresh tokens: labels, listing, refresh rotation and revocation."""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Final, override
from uuid import uuid4

import pytest
import sqlalchemy as sa
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from libs.hashing import sha256_hex
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.oauth import OAuthAccessToken, OAuthClient, OAuthGrant, OAuthRefreshToken
from repositories.oauth.access_token_repository import SQLAlchemyOAuthAccessTokenRepository
from repositories.oauth.grant_repository import (
    TOKEN_ROW_LABEL_INDEXED,
    SQLAlchemyGrantRepository,
)
from repositories.oauth.token_cache import TOKEN_CACHE_KEY_FMT
from services.authorization_server.contracts import (
    MAX_SIGN_INS_PER_SERVER,
    ClientKind,
    GrantKind,
    RevocationReason,
)
from services.authorization_server.ports import (
    NewGrant,
    OAuthConnection,
    RefreshRotation,
    StoredSecret,
    TokenRefusal,
)
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from services.openapi_resource.profile import OPENAPI_RESOURCE
from tests.helpers.unit.knowledge_agent import FakeRedis

NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)
CLIENT_ID = "dcr_client"
RESOURCES = (KNOWLEDGE_RESOURCE, OPENAPI_RESOURCE)


@dataclass
class Seeded:
    repository: SQLAlchemyGrantRepository
    sessions: sessionmaker[Session]
    redis: FakeRedis
    account_id: str
    tenant_id: str
    client_ref: str


@pytest.fixture
def seeded(sqlite_session_factory: sessionmaker[Session]) -> Seeded:
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Acme")
        account = Account(name="Mia", email="mia@example.com", status=AccountStatus.ACTIVE)
        client = OAuthClient(
            client_id=CLIENT_ID,
            client_id_hash=sha256_hex(CLIENT_ID),
            kind=ClientKind.DCR,
            name="Claude Code",
            redirect_uris=["http://127.0.0.1/callback"],
        )
        session.add_all([tenant, account, client])
        session.flush()
        session.add(TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.NORMAL))
        ids = (account.id, tenant.id, client.id)
    redis = FakeRedis()
    return Seeded(
        repository=SQLAlchemyGrantRepository(
            session_factory=sqlite_session_factory, redis_client=redis, clock=lambda: NOW
        ),
        sessions=sqlite_session_factory,
        redis=redis,
        account_id=ids[0],
        tenant_id=ids[1],
        client_ref=ids[2],
    )


class CacheOutage(FakeRedis):
    """Redis that cannot delete a key."""

    @override
    def delete(self, *names: str | bytes) -> int:
        raise RedisConnectionError("redis is down")


@pytest.fixture
def seeded_in_outage(seeded: Seeded) -> Seeded:
    repository = SQLAlchemyGrantRepository(
        session_factory=seeded.sessions, redis_client=CacheOutage(), clock=lambda: NOW
    )
    return replace(seeded, repository=repository)


def _grant(
    seeded: Seeded, *, name: str = "Claude Code", tenant: bool = True, expires_at: datetime | None = None
) -> NewGrant:
    return NewGrant(
        grant_id=str(uuid4()),
        account_id=seeded.account_id,
        tenant_id=seeded.tenant_id if tenant else None,
        kind=GrantKind.OAUTH,
        name=name,
        scope="knowledge:read",
        client_ref=seeded.client_ref,
        expires_at=expires_at,
    )


def _secret(label: str) -> StoredSecret:
    return StoredSecret(token_hash=sha256_hex(label), expires_at=NOW + timedelta(days=1))


def _connect(seeded: Seeded, grant: NewGrant) -> None:
    seeded.repository.connect(
        OAuthConnection(
            spec=KNOWLEDGE_RESOURCE,
            grant=grant,
            access=_secret("access-of-refresh-1"),
            refresh=_secret("refresh-1"),
            used_at=NOW,
            sign_in_limit=MAX_SIGN_INS_PER_SERVER,
        )
    )


def _rotation(*, client_id: str = CLIENT_ID, refresh: StoredSecret | None = None) -> RefreshRotation:
    return RefreshRotation(
        spec=KNOWLEDGE_RESOURCE,
        token_hash=sha256_hex("refresh-1"),
        client_id=client_id,
        names_resource=True,
        access=_secret("access-2"),
        refresh=refresh or _secret("refresh-2"),
        now=NOW,
    )


def _revoked(seeded: Seeded, grant_id: str) -> bool:
    with seeded.sessions() as session:
        return session.scalar(sa.select(OAuthGrant.revoked_at).where(OAuthGrant.id == grant_id)) is not None


def _labels(seeded: Seeded) -> list[tuple[str, str | None]]:
    with seeded.sessions() as session:
        return list(session.execute(sa.select(OAuthAccessToken.device_label, OAuthAccessToken.grant_id)).tuples())


def test_a_long_workspace_name_keeps_the_grant_id_inside_the_indexed_label(seeded: Seeded) -> None:
    with seeded.sessions.begin() as session:
        session.execute(sa.update(Tenant).where(Tenant.id == seeded.tenant_id).values(name="w" * 255))
    seeded.repository.issue_personal(KNOWLEDGE_RESOURCE, _grant(seeded), _secret("token"))
    ((label, grant_id),) = _labels(seeded)
    assert label.endswith(f" · {grant_id}")
    assert len(label) == TOKEN_ROW_LABEL_INDEXED


@pytest.mark.parametrize(
    ("expires_at", "revoked", "listed"),
    [
        pytest.param(None, False, True, id="no-expiry"),
        pytest.param(NOW + timedelta(seconds=1), False, True, id="expires-later"),
        pytest.param(NOW, False, False, id="expires-now"),
        pytest.param(None, True, False, id="revoked"),
    ],
)
# spec: knowledge-agent-access/expired-token
# spec: knowledge-agent-access/refresh-token-lapsed-unused
def test_only_live_grants_are_listed(seeded: Seeded, expires_at: datetime | None, revoked: bool, listed: bool) -> None:
    grant = _grant(seeded, expires_at=expires_at)
    _connect(seeded, grant)
    if revoked:
        seeded.repository.revoke((grant.grant_id,), resources=RESOURCES, reason=RevocationReason.DISCONNECTED)
    mine = seeded.repository.account_connections(account_id=seeded.account_id, resources=RESOURCES, now=NOW)
    workspace = seeded.repository.workspace_connections(tenant_id=seeded.tenant_id, resources=RESOURCES, now=NOW)
    assert [c.grant_id for c in mine] == ([grant.grant_id] if listed else [])
    assert [c.grant_id for c in workspace] == ([grant.grant_id] if listed else [])


def test_a_listing_names_the_resource_and_skips_other_resources(seeded: Seeded) -> None:
    grant = _grant(seeded)
    _connect(seeded, grant)
    (listed,) = seeded.repository.account_connections(account_id=seeded.account_id, resources=RESOURCES, now=NOW)
    assert (listed.resource_path, listed.resource_name, listed.client_name) == (
        KNOWLEDGE_RESOURCE.path,
        KNOWLEDGE_RESOURCE.name,
        "Claude Code",
    )
    other = seeded.repository.account_connections(account_id=seeded.account_id, resources=(OPENAPI_RESOURCE,), now=NOW)
    assert other == ()


def test_rotation_issues_a_new_pair_and_drops_the_old_bearer_from_the_cache(seeded: Seeded) -> None:
    grant = _grant(seeded)
    _connect(seeded, grant)
    old_key = TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex("access-of-refresh-1"))
    seeded.redis.setex(old_key, 60, "cached")

    assert seeded.repository.rotate_refresh(_rotation()) == "knowledge:read"

    assert old_key not in seeded.redis.values
    with seeded.sessions() as session:
        bearer = session.scalar(
            sa.select(OAuthAccessToken.token_hash).where(OAuthAccessToken.grant_id == grant.grant_id)
        )
        refresh_hashes = set(session.scalars(sa.select(OAuthRefreshToken.token_hash)))
    assert bearer == sha256_hex("access-2")
    assert refresh_hashes == {sha256_hex("refresh-1"), sha256_hex("refresh-2")}


def test_rotation_moves_the_sign_in_end_to_the_new_refresh_token(seeded: Seeded) -> None:
    grant = _grant(seeded, expires_at=NOW + timedelta(days=1))
    _connect(seeded, grant)
    later = NOW + timedelta(days=30)

    seeded.repository.rotate_refresh(
        _rotation(refresh=StoredSecret(token_hash=sha256_hex("refresh-2"), expires_at=later))
    )

    with seeded.sessions() as session:
        expires_at = session.scalar(sa.select(OAuthGrant.expires_at).where(OAuthGrant.id == grant.grant_id))
    assert expires_at is not None
    assert expires_at.replace(tzinfo=UTC) == later


def test_a_revoked_grant_refuses_rotation_before_the_client_is_compared(seeded: Seeded) -> None:
    grant = _grant(seeded)
    _connect(seeded, grant)
    # The row stays so the lookup reaches the grant; revocation normally deletes it.
    with seeded.sessions.begin() as session:
        session.execute(sa.update(OAuthGrant).where(OAuthGrant.id == grant.grant_id).values(revoked_at=NOW))
    assert seeded.repository.rotate_refresh(_rotation(client_id="someone-else")) is TokenRefusal.INVALID


def test_revoke_ends_each_listed_grant_of_the_given_resources_only(seeded: Seeded) -> None:
    knowledge = _grant(seeded)
    openapi = _grant(seeded, tenant=False)
    _connect(seeded, knowledge)
    seeded.repository.issue_personal(OPENAPI_RESOURCE, openapi, _secret("openapi-token"))
    seeded.redis.setex(TOKEN_CACHE_KEY_FMT.format(hash=sha256_hex("access-of-refresh-1")), 60, "cached")

    seeded.repository.revoke(
        (knowledge.grant_id, openapi.grant_id, str(uuid4())),
        resources=(KNOWLEDGE_RESOURCE,),
        reason=RevocationReason.REPLACED,
    )

    assert _revoked(seeded, knowledge.grant_id)
    assert not _revoked(seeded, openapi.grant_id)
    assert seeded.redis.values == {}
    with seeded.sessions() as session:
        assert session.scalars(sa.select(OAuthRefreshToken)).all() == []


def test_revoke_owned_ends_the_owners_grant_even_once_expired(seeded: Seeded) -> None:
    grant = _grant(seeded, expires_at=NOW - timedelta(days=1))
    seeded.repository.issue_personal(KNOWLEDGE_RESOURCE, grant, _secret("token"))

    def revoke(account_id: str) -> bool:
        return seeded.repository.revoke_owned(
            account_id=account_id, grant_id=grant.grant_id, resources=RESOURCES, reason=RevocationReason.DISCONNECTED
        )

    assert revoke(str(uuid4())) is False
    assert revoke(seeded.account_id) is True
    assert revoke(seeded.account_id) is False


def test_a_cache_outage_does_not_keep_a_disconnected_grant_alive(seeded_in_outage: Seeded) -> None:
    grant = _grant(seeded_in_outage)
    _connect(seeded_in_outage, grant)

    assert seeded_in_outage.repository.revoke_owned(
        account_id=seeded_in_outage.account_id,
        grant_id=grant.grant_id,
        resources=RESOURCES,
        reason=RevocationReason.DISCONNECTED,
    )

    assert _revoked(seeded_in_outage, grant.grant_id)


def test_a_cache_outage_does_not_keep_a_grant_alive_after_a_used_refresh_token_returns(
    seeded_in_outage: Seeded,
) -> None:
    grant = _grant(seeded_in_outage)
    _connect(seeded_in_outage, grant)
    assert seeded_in_outage.repository.rotate_refresh(_rotation()) == "knowledge:read"

    assert seeded_in_outage.repository.rotate_refresh(_rotation()) is TokenRefusal.REUSED

    assert _revoked(seeded_in_outage, grant.grant_id)


def test_the_cache_is_cleared_only_once_the_revocation_is_stored(seeded: Seeded) -> None:
    grant = _grant(seeded)
    _connect(seeded, grant)
    stored_when_cleared: list[bool] = []

    class ObservingRedis(FakeRedis):
        @override
        def delete(self, *names: str | bytes) -> int:
            stored_when_cleared.append(_revoked(seeded, grant.grant_id))
            return super().delete(*names)

    repository = SQLAlchemyGrantRepository(
        session_factory=seeded.sessions, redis_client=ObservingRedis(), clock=lambda: NOW
    )
    repository.revoke((grant.grant_id,), resources=RESOURCES, reason=RevocationReason.DISCONNECTED)

    assert stored_when_cleared == [True]


_GRANT_TABLES: Final = frozenset(
    {OAuthGrant.__tablename__, OAuthAccessToken.__tablename__, OAuthRefreshToken.__tablename__}
)


def _locked_or_written(statement: object) -> str | None:
    """The table a statement locks or writes, if it does either; SQLite drops ``FOR UPDATE``, the statement keeps it."""
    if isinstance(statement, sa.Insert | sa.Update | sa.Delete):
        return statement.table.name  # pyrefly: ignore[missing-attribute]
    if isinstance(statement, sa.Select) and statement._for_update_arg is not None:
        return statement.get_final_froms()[0].name  # pyrefly: ignore[missing-attribute]
    return None


def _grant_table(statement: object) -> str | None:
    """The grant table a statement locks or writes; None for any other statement."""
    table = _locked_or_written(statement)
    return table if table in _GRANT_TABLES else None


@contextmanager
def _grant_rows_touched(sessions: sessionmaker[Session]) -> Generator[list[str]]:
    """Every lock or write on a grant's tables, in the order the database receives them."""
    touched: list[str] = []
    engine = sessions.kw["bind"]

    def record(_conn: object, statement: object, *_: object) -> None:
        table = _grant_table(statement)
        if table is not None:
            touched.append(table)

    event.listen(engine, "before_execute", record)
    try:
        yield touched
    finally:
        event.remove(engine, "before_execute", record)


def _bearers(seeded: Seeded) -> SQLAlchemyOAuthAccessTokenRepository:
    return SQLAlchemyOAuthAccessTokenRepository(session_factory=seeded.sessions, redis_client=seeded.redis)


def _bearer_id(seeded: Seeded, grant_id: str) -> str:
    with seeded.sessions() as session:
        return session.scalar(sa.select(OAuthAccessToken.id).where(OAuthAccessToken.grant_id == grant_id)) or ""


_WRITES_OF_A_GRANT: Final[dict[str, Callable[[Seeded, str], object]]] = {
    "refresh": lambda seeded, _: seeded.repository.rotate_refresh(_rotation()),
    "disconnect": lambda seeded, grant_id: seeded.repository.revoke_owned(
        account_id=seeded.account_id, grant_id=grant_id, resources=RESOURCES, reason=RevocationReason.DISCONNECTED
    ),
    "revoke": lambda seeded, grant_id: seeded.repository.revoke(
        (grant_id,), resources=RESOURCES, reason=RevocationReason.REPLACED
    ),
    "revoke_by_token": lambda seeded, _: seeded.repository.revoke_by_token(
        sha256_hex("refresh-1"), resources=RESOURCES, reason=RevocationReason.CLIENT_REVOCATION
    ),
    "end_session": lambda seeded, grant_id: _bearers(seeded).revoke(
        account_id=seeded.account_id, token_id=_bearer_id(seeded, grant_id), revoked_at=NOW
    ),
    "record_use": lambda seeded, grant_id: _bearers(seeded).record_use(
        token_id=_bearer_id(seeded, grant_id), grant_id=grant_id
    ),
}


@pytest.mark.parametrize("write", _WRITES_OF_A_GRANT.values(), ids=_WRITES_OF_A_GRANT.keys())
def test_every_write_of_a_grant_takes_the_grant_row_first(
    seeded: Seeded, write: Callable[[Seeded, str], object]
) -> None:
    """One lock order on a grant's rows, so a refresh and a disconnect of one grant queue instead of deadlocking."""
    grant = _grant(seeded)
    _connect(seeded, grant)

    with _grant_rows_touched(seeded.sessions) as touched:
        write(seeded, grant.grant_id)

    assert touched[0] == OAuthGrant.__tablename__

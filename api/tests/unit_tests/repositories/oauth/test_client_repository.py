"""OAuth clients: dynamic registration with its idle purge."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from libs.hashing import sha256_hex
from models.oauth import OAuthClient, OAuthGrant
from repositories.oauth.client_repository import SQLAlchemyOAuthClientRepository
from services.authorization_server.contracts import ClientKind, GrantKind

NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)


def _old_dcr_client(sessions: sessionmaker[Session], client_id: str, *, grant_expires_at: datetime | None) -> str:
    with sessions.begin() as session:
        client = OAuthClient(
            client_id=client_id,
            client_id_hash=sha256_hex(client_id),
            kind=ClientKind.DCR,
            name="Old",
            redirect_uris=["http://127.0.0.1/callback"],
            last_used_at=NOW - timedelta(days=60),
        )
        session.add(client)
        session.flush()
        if grant_expires_at is not None:
            session.add(
                OAuthGrant(
                    tenant_id=None,
                    account_id="account",
                    resource="/openapi/v1/mcp",
                    kind=GrantKind.OAUTH,
                    name="Old",
                    scope="openapi:read",
                    client_ref=client.id,
                    expires_at=grant_expires_at,
                )
            )
        return client.id


# spec: knowledge-agent-access/deployment-ceiling
def test_registering_purges_idle_dynamic_clients_without_a_live_grant(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clients = SQLAlchemyOAuthClientRepository(session_factory=sqlite_session_factory)
    _old_dcr_client(sqlite_session_factory, "dcr_idle", grant_expires_at=None)
    _old_dcr_client(sqlite_session_factory, "dcr_lapsed", grant_expires_at=NOW - timedelta(days=1))
    _old_dcr_client(sqlite_session_factory, "dcr_in_use", grant_expires_at=NOW + timedelta(days=1))

    clients.register_dynamic(
        client_id="dcr_new",
        name="New",
        redirect_uris=["http://127.0.0.1/cb"],
        purge_idle_before=NOW - timedelta(days=30),
        now=NOW,
    )

    assert clients.find("dcr_idle") is None
    assert clients.find("dcr_lapsed") is None
    assert clients.find("dcr_in_use") is not None
    registered = clients.find("dcr_new")
    assert registered is not None
    assert (registered.kind, registered.name, registered.redirect_uris) == (
        ClientKind.DCR,
        "New",
        ("http://127.0.0.1/cb",),
    )

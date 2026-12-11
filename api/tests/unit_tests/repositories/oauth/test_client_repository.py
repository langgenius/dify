"""OAuth clients: dynamic registration with its idle purge."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from libs.hashing import sha256_hex
from models.oauth import OAuthClient, OAuthGrant
from repositories.oauth.client_repository import SQLAlchemyOAuthClientRepository
from services.authorization_server.contracts import ClientKind, GrantKind

NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)


def _old_dcr_client(sessions: sessionmaker[Session], client_id: str, *, with_live_grant: bool) -> str:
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
        if with_live_grant:
            session.add(
                OAuthGrant(
                    tenant_id=None,
                    account_id="account",
                    resource="/openapi/v1/mcp",
                    kind=GrantKind.OAUTH,
                    name="Old",
                    scope="openapi:read",
                    client_ref=client.id,
                )
            )
        return client.id


def test_registering_purges_idle_dynamic_clients_without_a_live_grant(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    clients = SQLAlchemyOAuthClientRepository(session_factory=sqlite_session_factory)
    _old_dcr_client(sqlite_session_factory, "dcr_idle", with_live_grant=False)
    _old_dcr_client(sqlite_session_factory, "dcr_in_use", with_live_grant=True)

    clients.register_dynamic(
        client_id="dcr_new",
        name="New",
        redirect_uris=["http://127.0.0.1/cb"],
        purge_idle_before=NOW - timedelta(days=30),
    )

    assert clients.find("dcr_idle") is None
    assert clients.find("dcr_in_use") is not None
    registered = clients.find("dcr_new")
    assert registered is not None
    assert (registered.kind, registered.name, registered.redirect_uris) == (
        ClientKind.DCR,
        "New",
        ("http://127.0.0.1/cb",),
    )

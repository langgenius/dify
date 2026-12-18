"""Public OAuth clients of the authorization server, found by the digest of their client id."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import override

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import ensure_aware_utc
from libs.hashing import sha256_hex
from models.oauth import OAuthClient, OAuthGrant
from repositories.oauth.grant_repository import live_grant
from services.authorization_server.contracts import ClientKind
from services.authorization_server.ports import ClientRecord, ClientStore


class SQLAlchemyOAuthClientRepository(ClientStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    @override
    def find(self, client_id: str) -> ClientRecord | None:
        with self._sessions() as session:
            row = _load(session, client_id)
            return None if row is None else _record(row)

    @override
    def register_dynamic(
        self, *, client_id: str, name: str, redirect_uris: Sequence[str], purge_idle_before: datetime, now: datetime
    ) -> None:
        with self._sessions.begin() as session:
            session.add(
                OAuthClient(
                    client_id=client_id,
                    client_id_hash=sha256_hex(client_id),
                    kind=ClientKind.DCR,
                    name=name,
                    redirect_uris=list(redirect_uris),
                )
            )
            active_grant = sa.exists().where(OAuthGrant.client_ref == OAuthClient.id, live_grant(now))
            session.execute(
                sa.delete(OAuthClient)
                .where(
                    OAuthClient.kind == ClientKind.DCR,
                    sa.func.coalesce(OAuthClient.last_used_at, OAuthClient.created_at) < purge_idle_before,
                    ~active_grant,
                )
                .execution_options(synchronize_session=False)
            )

    @override
    def save_metadata(
        self, *, client_id: str, name: str, redirect_uris: Sequence[str], fetched_at: datetime
    ) -> ClientRecord:
        with self._sessions.begin() as session:
            row = _load(session, client_id)
            if row is None:
                row = OAuthClient(
                    client_id=client_id,
                    client_id_hash=sha256_hex(client_id),
                    kind=ClientKind.CIMD,
                    name=name,
                    redirect_uris=list(redirect_uris),
                )
                session.add(row)
            row.name = name
            row.redirect_uris = list(redirect_uris)
            row.metadata_fetched_at = fetched_at
            session.flush()
            return _record(row)


def _load(session: Session, client_id: str) -> OAuthClient | None:
    return session.scalar(sa.select(OAuthClient).where(OAuthClient.client_id_hash == sha256_hex(client_id)))


def _record(row: OAuthClient) -> ClientRecord:
    return ClientRecord(
        id=row.id,
        client_id=row.client_id,
        kind=ClientKind(row.kind),
        name=row.name,
        redirect_uris=tuple(row.redirect_uris),
        metadata_fetched_at=ensure_aware_utc(row.metadata_fetched_at),
    )

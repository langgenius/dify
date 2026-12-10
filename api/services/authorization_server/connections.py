"""An account's connections across every registered MCP server, and personal tokens minted on one of them."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import starmap

import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from models.oauth import OAuthClient, OAuthGrant
from services.authorization_server.contracts import (
    AccessError,
    Clock,
    Connection,
    ConnectionDirectory,
    GrantIssuer,
    GrantKind,
    IssuedToken,
    aware,
    utcnow,
)
from services.authorization_server.registry import ProtectedResource, ResourceRegistry

TOKEN_HINT_LENGTH = 4
# The shared bearer table requires an expiry; a personal token that never expires gets this one.
_NEVER_EXPIRES = datetime(2999, 12, 31, tzinfo=UTC)
_LISTED_AT_MOST = 500
_REVOKED_BY_OWNER = "disconnected"


class Connections(ConnectionDirectory):
    """Reads and ends grants of every registered server; a grant is ended through its own server's store."""

    def __init__(
        self, *, resources: ResourceRegistry, session_maker: sessionmaker[Session], clock: Clock = utcnow
    ) -> None:
        self._resources = resources
        self._sessions = session_maker
        self._now = clock

    def list_connections(self, *, account_id: str) -> tuple[Connection, ...]:
        return self._listed(OAuthGrant.account_id == account_id, OAuthGrant.resource.in_(self._resources.paths()))

    def list_workspace_connections(self, *, tenant_id: str, resource_path: str) -> tuple[Connection, ...]:
        served = self._served(resource_path)
        return self._listed(OAuthGrant.tenant_id == tenant_id, OAuthGrant.resource.in_(served.spec.paths))

    def revoke_connection(self, *, account_id: str, grant_id: str) -> None:
        with self._sessions.begin() as session:
            # An expired grant can still be ended, which also clears its token row.
            grant = session.scalar(
                sa.select(OAuthGrant)
                .where(
                    OAuthGrant.id == grant_id,
                    OAuthGrant.account_id == account_id,
                    OAuthGrant.resource.in_(self._resources.paths()),
                    OAuthGrant.revoked_at.is_(None),
                )
                .with_for_update()
            )
            if grant is None:
                raise AccessError(404, "connection_not_found", "Connection not found")
            self._served(grant.resource).tokens.revoke_grant(session, grant.id, reason=_REVOKED_BY_OWNER)

    def _listed(self, *where: sa.ColumnElement[bool]) -> tuple[Connection, ...]:
        with self._sessions() as session:
            rows = session.execute(
                sa.select(OAuthGrant, OAuthClient.name)
                .outerjoin(OAuthClient, OAuthClient.id == OAuthGrant.client_ref)
                .where(
                    *where,
                    OAuthGrant.revoked_at.is_(None),
                    sa.or_(OAuthGrant.expires_at.is_(None), OAuthGrant.expires_at > self._now()),
                )
                .order_by(OAuthGrant.created_at.desc(), OAuthGrant.id.desc())
                .limit(_LISTED_AT_MOST)
            ).tuples()
            return tuple(starmap(self._connection, rows))

    def _connection(self, grant: OAuthGrant, client_name: str | None) -> Connection:
        served = self._served(grant.resource)
        return Connection(
            grant_id=grant.id,
            resource_path=served.spec.path,
            resource_name=served.spec.name,
            kind=GrantKind(grant.kind),
            name=grant.name,
            client_name=client_name,
            account_id=grant.account_id,
            tenant_id=grant.tenant_id,
            scopes=tuple(grant.scope.split()),
            created_at=aware(grant.created_at),
            expires_at=aware(grant.expires_at),
            last_used_at=aware(grant.last_used_at),
            token_hint=grant.token_hint,
        )

    def _served(self, path: str) -> ProtectedResource:
        served = self._resources.by_path(path)
        if served is None:
            raise ValueError(f"{path} is not the path of a registered resource")
        return served


class PersonalTokenIssuer(GrantIssuer):
    """Mints personal tokens on one server: a grant, its one bearer row, then the server's limits."""

    def __init__(self, *, resource: ProtectedResource, session_maker: sessionmaker[Session]) -> None:
        self._resource = resource
        self._sessions = session_maker

    def issue_personal_token(
        self,
        *,
        account_id: str,
        tenant_id: str,
        name: str,
        scopes: Sequence[str],
        expires_at: datetime | None,
        limits: object,
    ) -> IssuedToken:
        tokens = self._resource.tokens
        with self._sessions.begin() as session:
            grant = tokens.create_grant(
                session,
                account_id=account_id,
                tenant_id=tenant_id,
                kind=GrantKind.PERSONAL,
                name=name,
                scopes=list(scopes),
                client_ref=None,
                expires_at=expires_at,
            )
            # The bearer row needs a date; the grant, which is also checked, carries "never".
            token = tokens.upsert_bearer(session, grant, expires_at or _NEVER_EXPIRES)
            grant.token_hint = token[-TOKEN_HINT_LENGTH:]
            grant_id = grant.id
        self._resource.store_limits(self._sessions, grant_id=grant_id, tenant_id=tenant_id, limits=limits)
        return IssuedToken(grant_id=grant_id, token=token)

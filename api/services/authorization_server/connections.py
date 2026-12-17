"""An account's connections across every registered MCP server, and personal tokens minted on one of them."""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from datetime import UTC, datetime

from constants.oauth_bearer import TokenType
from libs.datetime_utils import utc_now
from libs.hashing import sha256_hex
from libs.uuid_utils import uuidv7
from services.authorization_server.contracts import (
    Clock,
    Connection,
    ConnectionDirectory,
    GrantIssuer,
    GrantKind,
    IssuedToken,
    RevocationReason,
)
from services.authorization_server.errors import ConnectionNotFoundError
from services.authorization_server.ports import GrantRepository, NewGrant, StoredSecret
from services.authorization_server.registry import ProtectedResource, ResourceRegistry

TOKEN_HINT_LENGTH = 4
# The shared bearer table requires an expiry; a personal token that never expires gets this one.
_NEVER_EXPIRES = datetime(2999, 12, 31, tzinfo=UTC)


class Connections(ConnectionDirectory):
    """Reads and ends grants on one registered server at a time."""

    def __init__(self, *, resources: ResourceRegistry, grants: GrantRepository, clock: Clock = utc_now) -> None:
        self._resources = resources
        self._grants = grants
        self._now = clock

    def list_connections(self, *, account_id: str, resource_path: str) -> tuple[Connection, ...]:
        served = self._resources.served(resource_path)
        return self._grants.account_connections(account_id=account_id, resources=(served.spec,), now=self._now())

    def list_workspace_connections(self, *, tenant_id: str, resource_path: str) -> tuple[Connection, ...]:
        served = self._resources.served(resource_path)
        return self._grants.workspace_connections(tenant_id=tenant_id, resources=(served.spec,), now=self._now())

    def revoke_connection(self, *, account_id: str, grant_id: str, resource_path: str) -> None:
        revoked = self._grants.revoke_owned(
            account_id=account_id,
            grant_id=grant_id,
            resources=(self._resources.served(resource_path).spec,),
            reason=RevocationReason.DISCONNECTED,
        )
        if not revoked:
            raise ConnectionNotFoundError()


class PersonalTokenIssuer(GrantIssuer):
    """Mints personal tokens on one server: a grant, its one bearer row, then the server's limits."""

    def __init__(self, *, resource: ProtectedResource, grants: GrantRepository) -> None:
        self._resource = resource
        self._grants = grants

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
        spec = self._resource.spec
        token = f"{TokenType.OAUTH_ACCOUNT.prefix}{secrets.token_urlsafe(32)}"
        grant_id = str(uuidv7())
        self._grants.issue_personal(
            spec,
            NewGrant(
                grant_id=grant_id,
                account_id=account_id,
                tenant_id=tenant_id,
                kind=GrantKind.PERSONAL,
                name=name,
                scope=" ".join(scopes) or spec.default_scope,
                client_ref=None,
                expires_at=expires_at,
                token_hint=token[-TOKEN_HINT_LENGTH:],
            ),
            # The bearer row needs a date; the grant, which is also checked, carries "never".
            StoredSecret(token_hash=sha256_hex(token), expires_at=expires_at or _NEVER_EXPIRES),
        )
        self._resource.store_limits(self._grants, grant_id=grant_id, tenant_id=tenant_id, limits=limits)
        return IssuedToken(grant_id=grant_id, token=token)

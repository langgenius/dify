"""Grants of the authorization server: the connection rows, their bearer row and their refresh tokens.

One ``OAuthGrant`` per connection, one ``oauth_access_tokens`` row per grant (rotated in place) and,
for OAuth connections, rotating refresh tokens. A grant ends together with its bearer row and
refresh tokens, whoever ends it: the Console, the revocation endpoint, replay detection or the
account's session list (``access_token_repository``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Final, NamedTuple, override

import sqlalchemy as sa
from redis.exceptions import RedisError
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import ACCOUNT_ISSUER_SENTINEL, TokenType
from libs.datetime_utils import ensure_aware_utc, utc_now
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin
from models.oauth import OAuthAccessToken, OAuthClient, OAuthGrant, OAuthRefreshToken
from repositories.oauth.token_cache import TokenCacheClient, invalidate_oauth_token_cache
from services.authorization_server.contracts import Connection, GrantKind, ResourceSpec, RevocationReason
from services.authorization_server.ports import (
    GrantRepository,
    NewGrant,
    OAuthConnection,
    RefreshRefusal,
    RefreshRotation,
    StoredSecret,
)

logger = logging.getLogger(__name__)

ALL_WORKSPACES_LABEL = "All workspaces"
# The length of ``device_label`` that MySQL's uniqueness index reads.
TOKEN_ROW_LABEL_INDEXED: Final = 191
_LISTED_AT_MOST = 500


def live_grant(now: datetime) -> sa.ColumnElement[bool]:
    """A grant neither revoked nor expired at ``now``; every read of a usable grant uses this clause."""
    return sa.and_(
        OAuthGrant.revoked_at.is_(None),
        sa.or_(OAuthGrant.expires_at.is_(None), OAuthGrant.expires_at > now),
    )


def _other_sign_in(*, tenant_id: str | None, client_ref: str | None) -> sa.ColumnElement[bool]:
    """A grant a new sign-in of this client with this workspace reach does not replace."""
    return sa.or_(OAuthGrant.tenant_id.is_distinct_from(tenant_id), OAuthGrant.client_ref.is_distinct_from(client_ref))


class GrantRevocation(NamedTuple):
    """What ending a grant changed, for the caller's cache invalidation and audit trail."""

    newly_revoked: bool
    token_hashes: tuple[str, ...]


def revoke_grant_rows(session: Session, grant_id: str, *, revoked_at: datetime) -> GrantRevocation:
    """Mark the grant revoked, retire its bearer row and delete its refresh tokens, in the caller's transaction.

    For the repositories of this package only, which run it inside a transaction they own.
    Idempotent: returns the bearer hashes that were live and whether this call revoked the grant.
    """
    result = session.execute(
        sa.update(OAuthGrant)
        .where(OAuthGrant.id == grant_id, OAuthGrant.revoked_at.is_(None))
        .values(revoked_at=revoked_at)
        .execution_options(synchronize_session=False)
    )
    hashes = session.scalars(
        sa.select(OAuthAccessToken.token_hash).where(
            OAuthAccessToken.grant_id == grant_id,
            OAuthAccessToken.token_hash.is_not(None),
        )
    ).all()
    session.execute(
        sa.update(OAuthAccessToken)
        .where(OAuthAccessToken.grant_id == grant_id, OAuthAccessToken.revoked_at.is_(None))
        .values(revoked_at=revoked_at, token_hash=None)
        .execution_options(synchronize_session=False)
    )
    session.execute(
        sa.delete(OAuthRefreshToken)
        .where(OAuthRefreshToken.grant_id == grant_id)
        .execution_options(synchronize_session=False)
    )
    return GrantRevocation(
        newly_revoked=isinstance(result, CursorResult) and result.rowcount == 1,
        token_hashes=tuple(token_hash for token_hash in hashes if token_hash),
    )


def _spec_of(resources: Sequence[ResourceSpec], path: str | None) -> ResourceSpec | None:
    return next((spec for spec in resources if path in spec.paths), None)


def _paths(resources: Sequence[ResourceSpec]) -> tuple[str, ...]:
    return tuple(path for spec in resources for path in spec.paths)


class SQLAlchemyGrantRepository(GrantRepository):
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        redis_client: TokenCacheClient,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = session_factory
        self._redis = redis_client
        self._now = clock

    @override
    def connect(self, connection: OAuthConnection) -> tuple[str, ...]:
        grant = connection.grant
        with self._sessions.begin() as session:
            previous = session.scalars(
                sa.select(OAuthGrant.id).where(
                    OAuthGrant.resource.in_(connection.spec.paths),
                    OAuthGrant.account_id == grant.account_id,
                    ~_other_sign_in(tenant_id=grant.tenant_id, client_ref=grant.client_ref),
                    OAuthGrant.revoked_at.is_(None),
                )
            ).all()
            self._insert_grant(session, connection.spec, grant)
            session.execute(
                sa.update(OAuthClient)
                .where(OAuthClient.id == grant.client_ref)
                .values(last_used_at=connection.used_at)
                .execution_options(synchronize_session=False)
            )
            self._issue(
                session,
                connection.spec,
                grant_id=grant.grant_id,
                access=connection.access,
                refresh=connection.refresh,
                now=connection.used_at,
            )
        return tuple(previous)

    @override
    def count_other_sign_ins(
        self, *, spec: ResourceSpec, account_id: str, tenant_id: str | None, client_ref: str, now: datetime
    ) -> int:
        with self._sessions() as session:
            return (
                session.scalar(
                    sa.select(sa.func.count())
                    .select_from(OAuthGrant)
                    .where(
                        OAuthGrant.resource.in_(spec.paths),
                        OAuthGrant.account_id == account_id,
                        OAuthGrant.kind == GrantKind.OAUTH,
                        _other_sign_in(tenant_id=tenant_id, client_ref=client_ref),
                        live_grant(now),
                    )
                )
                or 0
            )

    @override
    def issue_personal(self, spec: ResourceSpec, grant: NewGrant, access: StoredSecret) -> None:
        with self._sessions.begin() as session:
            self._insert_grant(session, spec, grant)
            self._upsert_bearer(session, spec, grant.grant_id, access)

    @override
    def refresh_token_resource(self, token_hash: str) -> str | None:
        with self._sessions() as session:
            return session.scalar(
                sa.select(OAuthGrant.resource)
                .join(OAuthRefreshToken, OAuthRefreshToken.grant_id == OAuthGrant.id)
                .where(OAuthRefreshToken.token_hash == token_hash)
            )

    @override
    def rotate_refresh(self, rotation: RefreshRotation) -> str | RefreshRefusal:
        with self._sessions.begin() as session:
            row = session.scalar(
                sa.select(OAuthRefreshToken)
                .where(OAuthRefreshToken.token_hash == rotation.token_hash)
                .with_for_update()
            )
            grant = session.get(OAuthGrant, row.grant_id) if row else None
            if row is None or grant is None or grant.revoked_at is not None:
                return RefreshRefusal.INVALID
            refusal = self._refresh_refusal(session, rotation, row, grant)
            if refusal is not None:
                return refusal
            row.rotated_at = rotation.now
            replaced_hash = self._issue(
                session,
                rotation.spec,
                grant_id=grant.id,
                access=rotation.access,
                refresh=rotation.refresh,
                now=rotation.now,
            )
            grant.expires_at = rotation.refresh.expires_at
            scope = grant.scope
        if replaced_hash:
            self._invalidate_rotated(replaced_hash)
        return scope

    def _refresh_refusal(
        self, session: Session, rotation: RefreshRotation, row: OAuthRefreshToken, grant: OAuthGrant
    ) -> RefreshRefusal | None:
        client = session.get(OAuthClient, grant.client_ref) if grant.client_ref else None
        if client is None or rotation.client_id != client.client_id:
            return RefreshRefusal.OTHER_CLIENT
        if row.rotated_at is not None:
            # Refresh tokens rotate: a second use means a copy leaked. End the whole connection.
            self._revoke(session, rotation.spec, grant.id, reason=RevocationReason.REFRESH_TOKEN_REUSED)
            return RefreshRefusal.REUSED
        if ensure_aware_utc(row.expires_at) <= rotation.now or not _member_active(session, grant):
            return RefreshRefusal.NO_LONGER_VALID
        if not rotation.names_resource:
            return RefreshRefusal.WRONG_RESOURCE
        return None

    @override
    def revoke(self, grant_ids: Sequence[str], *, resources: Sequence[ResourceSpec], reason: RevocationReason) -> None:
        with self._sessions.begin() as session:
            for grant_id in grant_ids:
                # A redemption that has not committed has no row yet.
                path = session.scalar(sa.select(OAuthGrant.resource).where(OAuthGrant.id == grant_id))
                spec = _spec_of(resources, path)
                if spec is not None:
                    self._revoke(session, spec, grant_id, reason=reason)

    @override
    def revoke_by_token(self, token_hash: str, *, resources: Sequence[ResourceSpec], reason: RevocationReason) -> None:
        with self._sessions.begin() as session:
            grants = sa.select(OAuthGrant.id, OAuthGrant.resource)
            found = (
                session.execute(
                    grants.join(OAuthAccessToken, OAuthAccessToken.grant_id == OAuthGrant.id).where(
                        OAuthAccessToken.token_hash == token_hash
                    )
                ).first()
                or session.execute(
                    grants.join(OAuthRefreshToken, OAuthRefreshToken.grant_id == OAuthGrant.id).where(
                        OAuthRefreshToken.token_hash == token_hash
                    )
                ).first()
            )
            spec = _spec_of(resources, found.resource) if found else None
            if found is not None and spec is not None:
                self._revoke(session, spec, found.id, reason=reason)

    @override
    def revoke_owned(
        self, *, account_id: str, grant_id: str, resources: Sequence[ResourceSpec], reason: RevocationReason
    ) -> bool:
        with self._sessions.begin() as session:
            # An expired grant can still be ended, which also clears its token row.
            resource = session.scalar(
                sa.select(OAuthGrant.resource)
                .where(
                    OAuthGrant.id == grant_id,
                    OAuthGrant.account_id == account_id,
                    OAuthGrant.resource.in_(_paths(resources)),
                    OAuthGrant.revoked_at.is_(None),
                )
                .with_for_update()
            )
            spec = _spec_of(resources, resource)
            if spec is None:
                return False
            self._revoke(session, spec, grant_id, reason=reason)
            return True

    @override
    def account_connections(
        self, *, account_id: str, resources: Sequence[ResourceSpec], now: datetime
    ) -> tuple[Connection, ...]:
        return self._listed(resources, now, OAuthGrant.account_id == account_id)

    @override
    def workspace_connections(
        self, *, tenant_id: str, resources: Sequence[ResourceSpec], now: datetime
    ) -> tuple[Connection, ...]:
        return self._listed(resources, now, OAuthGrant.tenant_id == tenant_id)

    def _listed(
        self, resources: Sequence[ResourceSpec], now: datetime, owner: sa.ColumnElement[bool]
    ) -> tuple[Connection, ...]:
        with self._sessions() as session:
            rows = session.execute(
                sa.select(OAuthGrant, OAuthClient.name)
                .outerjoin(OAuthClient, OAuthClient.id == OAuthGrant.client_ref)
                .where(owner, OAuthGrant.resource.in_(_paths(resources)), live_grant(now))
                .order_by(OAuthGrant.created_at.desc(), OAuthGrant.id.desc())
                .limit(_LISTED_AT_MOST)
            ).tuples()
            return tuple(_connection(resources, grant, client_name) for grant, client_name in rows)

    def _insert_grant(self, session: Session, spec: ResourceSpec, grant: NewGrant) -> None:
        row = OAuthGrant(
            tenant_id=grant.tenant_id,
            account_id=grant.account_id,
            resource=spec.path,
            kind=grant.kind,
            name=grant.name[:255],
            scope=grant.scope,
            client_ref=grant.client_ref,
            expires_at=grant.expires_at,
        )
        row.id = grant.grant_id
        row.token_hint = grant.token_hint
        session.add(row)
        session.flush()
        logger.info(
            "audit: %s grant_id=%s kind=%s",
            spec.audit_grant_created,
            grant.grant_id,
            grant.kind,
            extra={
                "audit": True,
                "grant_id": grant.grant_id,
                "account_id": grant.account_id,
                "tenant_id": grant.tenant_id,
            },
        )

    def _issue(
        self,
        session: Session,
        spec: ResourceSpec,
        *,
        grant_id: str,
        access: StoredSecret,
        refresh: StoredSecret,
        now: datetime,
    ) -> str | None:
        """Rotate the bearer, add a refresh token and purge expired ones; returns the replaced bearer hash."""
        replaced_hash = self._upsert_bearer(session, spec, grant_id, access)
        session.add(OAuthRefreshToken(grant_id=grant_id, token_hash=refresh.token_hash, expires_at=refresh.expires_at))
        session.execute(
            sa.delete(OAuthRefreshToken)
            .where(OAuthRefreshToken.grant_id == grant_id, OAuthRefreshToken.expires_at < now)
            .execution_options(synchronize_session=False)
        )
        return replaced_hash

    def _upsert_bearer(self, session: Session, spec: ResourceSpec, grant_id: str, access: StoredSecret) -> str | None:
        """One bearer row per grant, rotated in place like the device-flow tokens; returns the replaced hash."""
        row = session.scalar(sa.select(OAuthAccessToken).where(OAuthAccessToken.grant_id == grant_id).with_for_update())
        if row is None:
            grant = session.get_one(OAuthGrant, grant_id)
            account = session.get(Account, grant.account_id)
            session.add(
                OAuthAccessToken(
                    subject_email=account.email if account else "",
                    client_id=spec.token_row_client_id,
                    device_label=_token_row_label(session, grant),
                    prefix=TokenType.OAUTH_ACCOUNT.prefix,
                    expires_at=access.expires_at,
                    subject_issuer=ACCOUNT_ISSUER_SENTINEL,
                    account_id=grant.account_id,
                    token_hash=access.token_hash,
                    grant_id=grant.id,
                )
            )
            session.flush()
            return None
        replaced_hash = row.token_hash
        row.token_hash = access.token_hash
        row.expires_at = access.expires_at
        row.revoked_at = None
        session.flush()
        return replaced_hash

    def _invalidate_rotated(self, token_hash: str) -> None:
        """Drop a rotated bearer's cache entry once the rotation has committed.

        The rotation is already durable, so a cache outage must not fail the call (the caller would
        lose tokens it can no longer ask for again). Leaving the entry behind is safe:
        authentication compares the presented bearer with the row's current hash.
        """
        try:
            invalidate_oauth_token_cache(self._redis, token_hash)
        except RedisError:
            logger.warning("OAuth bearer cache entry was not dropped after rotation", exc_info=True)

    def _revoke(self, session: Session, spec: ResourceSpec, grant_id: str, *, reason: RevocationReason) -> None:
        revocation = revoke_grant_rows(session, grant_id, revoked_at=self._now())
        for token_hash in revocation.token_hashes:
            invalidate_oauth_token_cache(self._redis, token_hash)
        if revocation.newly_revoked:
            logger.info(
                "audit: %s grant_id=%s reason=%s",
                spec.audit_grant_revoked,
                grant_id,
                reason,
                extra={"audit": True, "grant_id": grant_id, "reason": reason},
            )


def _member_active(session: Session, grant: OAuthGrant) -> bool:
    """Whether the grant's account is active and, for a one-workspace grant, still a member of it."""
    status = session.scalar(sa.select(Account.status).where(Account.id == grant.account_id))
    if status != AccountStatus.ACTIVE:
        return False
    if grant.tenant_id is None:
        return True
    member = session.scalar(
        sa.select(TenantAccountJoin.id).where(
            TenantAccountJoin.tenant_id == grant.tenant_id,
            TenantAccountJoin.account_id == grant.account_id,
        )
    )
    return member is not None


def _token_row_label(session: Session, grant: OAuthGrant) -> str:
    workspace = ALL_WORKSPACES_LABEL
    if grant.tenant_id is not None:
        workspace = session.scalar(sa.select(Tenant.name).where(Tenant.id == grant.tenant_id)) or ""
    # The whole grant id keeps the (email, issuer, client, label) uniqueness of the token table.
    suffix = f" · {grant.id}"
    return f"{grant.name} · {workspace}"[: TOKEN_ROW_LABEL_INDEXED - len(suffix)] + suffix


def _connection(resources: Sequence[ResourceSpec], grant: OAuthGrant, client_name: str | None) -> Connection:
    spec = _spec_of(resources, grant.resource)
    if spec is None:
        raise ValueError(f"{grant.resource} is not the path of a listed resource")
    return Connection(
        grant_id=grant.id,
        resource_path=spec.path,
        resource_name=spec.name,
        kind=GrantKind(grant.kind),
        name=grant.name,
        client_name=client_name,
        account_id=grant.account_id,
        tenant_id=grant.tenant_id,
        scopes=tuple(grant.scope.split()),
        created_at=ensure_aware_utc(grant.created_at),
        expires_at=ensure_aware_utc(grant.expires_at),
        last_used_at=ensure_aware_utc(grant.last_used_at),
        token_hint=grant.token_hint,
    )

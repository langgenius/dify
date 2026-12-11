"""Connections and their tokens: the rows behind every bearer the authorization server issues.

One ``OAuthGrant`` per connection, one row in ``oauth_access_tokens`` per grant
(rotated in place) and, for OAuth connections, rotating refresh tokens. Every method works inside
the caller's session, so issuing and revoking stay atomic with whatever decided them.

The bearer cache is keyed by token hash. A rotated bearer's entry is dropped only after the
rotation commits: dropped earlier, a request racing the rotation could read the old hash from the
database and cache it again for the cache's whole lifetime. Authentication also compares the
presented bearer with the row's current hash, so a stale entry never admits a rotated bearer.
"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta
from typing import Any, Final

import sqlalchemy as sa
from redis.exceptions import RedisError
from sqlalchemy import event
from sqlalchemy.orm import Session

from constants.oauth_bearer import ACCOUNT_ISSUER_SENTINEL, REFRESH_TOKEN_PREFIX, TokenType
from libs.helper import sha256_hex
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin
from models.oauth import OAuthAccessToken, OAuthGrant, OAuthRefreshToken
from repositories.oauth_grant_repository import revoke_oauth_grant
from repositories.oauth_token_repository import invalidate_oauth_token_cache
from services.authorization_server.contracts import (
    AuthorizationRedis,
    AuthorizationServerSettings,
    Clock,
    GrantKind,
    ResourceSpec,
    RevocationReason,
)
from services.authorization_server.oauth import ACCESS_TOKEN_TTL_SECONDS

logger = logging.getLogger(__name__)


ALL_WORKSPACES_LABEL = "All workspaces"
# The length of ``device_label`` that MySQL's uniqueness index reads.
TOKEN_ROW_LABEL_INDEXED: Final = 191


def member_active(session: Session, grant: OAuthGrant) -> bool:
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


class GrantStore:
    """Creates and ends one resource's connections and mints their bearers, keeping the bearer cache in step."""

    def __init__(
        self,
        *,
        spec: ResourceSpec,
        settings: AuthorizationServerSettings,
        redis_client: AuthorizationRedis,
        clock: Clock,
    ) -> None:
        self._spec = spec
        self._settings = settings
        self._redis = redis_client
        self._now = clock

    def create_grant(
        self,
        session: Session,
        *,
        account_id: str,
        tenant_id: str | None,
        kind: GrantKind,
        name: str,
        scopes: list[str],
        client_ref: str | None,
        expires_at: datetime | None,
        grant_id: str | None = None,
    ) -> OAuthGrant:
        """Insert a connection to the store's resource and write the audit record.

        ``tenant_id`` None means every workspace the account belongs to. ``grant_id`` lets the
        caller fix the id before the row exists (the token endpoint reserves it against
        authorization-code replay); otherwise the model generates one.
        """
        grant = OAuthGrant(
            tenant_id=tenant_id,
            account_id=account_id,
            resource=self._spec.path,
            kind=kind,
            name=name[:255],
            scope=" ".join(scopes) or self._spec.default_scope,
            client_ref=client_ref,
            expires_at=expires_at,
        )
        if grant_id is not None:
            grant.id = grant_id
        session.add(grant)
        session.flush()
        logger.info(
            "audit: %s grant_id=%s kind=%s",
            self._spec.audit_grant_created,
            grant.id,
            kind,
            extra={"audit": True, "grant_id": grant.id, "account_id": account_id, "tenant_id": tenant_id},
        )
        return grant

    def revoke_grant(self, session: Session, grant_id: str, *, reason: RevocationReason) -> None:
        """End a connection: revoke its rows, drop its bearer from the cache, audit the first revocation."""
        revocation = revoke_oauth_grant(session, grant_id, revoked_at=self._now())
        for token_hash in revocation.token_hashes:
            invalidate_oauth_token_cache(self._redis, token_hash)
        if revocation.newly_revoked:
            logger.info(
                "audit: %s grant_id=%s reason=%s",
                self._spec.audit_grant_revoked,
                grant_id,
                reason,
                extra={"audit": True, "grant_id": grant_id, "reason": reason},
            )

    def upsert_bearer(self, session: Session, grant: OAuthGrant, expires_at: datetime) -> str:
        """One bearer row per connection, rotated in place like the device-flow tokens."""
        token = f"{TokenType.OAUTH_ACCOUNT.prefix}{secrets.token_urlsafe(32)}"
        row = session.scalar(sa.select(OAuthAccessToken).where(OAuthAccessToken.grant_id == grant.id).with_for_update())
        previous_hash = row.token_hash if row else None
        if row is None:
            account = session.get(Account, grant.account_id)
            row = OAuthAccessToken(
                subject_email=account.email if account else "",
                client_id=self._spec.token_row_client_id,
                device_label=self._token_row_label(session, grant),
                prefix=TokenType.OAUTH_ACCOUNT.prefix,
                expires_at=expires_at,
                subject_issuer=ACCOUNT_ISSUER_SENTINEL,
                account_id=grant.account_id,
                token_hash=sha256_hex(token),
                grant_id=grant.id,
            )
            session.add(row)
        else:
            row.token_hash = sha256_hex(token)
            row.expires_at = expires_at
            row.revoked_at = None
        session.flush()
        if previous_hash:
            self._invalidate_after_commit(session, previous_hash)
        return token

    def _invalidate_after_commit(self, session: Session, token_hash: str) -> None:
        """Drop a bearer's cache entry once the session's transaction has committed.

        The rotation is already durable when this runs, so a cache outage must not fail the call
        (the caller would lose tokens it can no longer ask for again). Leaving the entry behind
        is safe: authentication compares the presented bearer with the row's current hash.
        """
        redis = self._redis

        def invalidate(_session: Session) -> None:
            try:
                invalidate_oauth_token_cache(redis, token_hash)
            except RedisError:
                logger.warning("OAuth bearer cache entry was not dropped after rotation", exc_info=True)

        event.listen(session, "after_commit", invalidate, once=True)

    def issue_tokens(self, session: Session, grant: OAuthGrant) -> dict[str, Any]:
        """Rotate the access token, add a refresh token and return the RFC 6749 token response."""
        now = self._now()
        access_token = self.upsert_bearer(session, grant, now + timedelta(seconds=ACCESS_TOKEN_TTL_SECONDS))
        refresh_token = f"{REFRESH_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        session.add(
            OAuthRefreshToken(
                grant_id=grant.id,
                token_hash=sha256_hex(refresh_token),
                expires_at=now + self._settings.refresh_token_ttl,
            )
        )
        session.execute(
            sa.delete(OAuthRefreshToken)
            .where(
                OAuthRefreshToken.grant_id == grant.id,
                OAuthRefreshToken.expires_at < now,
            )
            .execution_options(synchronize_session=False)
        )
        return {
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": ACCESS_TOKEN_TTL_SECONDS,
            "refresh_token": refresh_token,
            "scope": grant.scope,
        }

    @staticmethod
    def _token_row_label(session: Session, grant: OAuthGrant) -> str:
        workspace = ALL_WORKSPACES_LABEL
        if grant.tenant_id is not None:
            workspace = session.scalar(sa.select(Tenant.name).where(Tenant.id == grant.tenant_id)) or ""
        # The whole grant id keeps the (email, issuer, client, label) uniqueness of the token table.
        suffix = f" · {grant.id}"
        return f"{grant.name} · {workspace}"[: TOKEN_ROW_LABEL_INDEXED - len(suffix)] + suffix

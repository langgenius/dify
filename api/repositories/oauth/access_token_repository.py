"""The ``oauth_access_tokens`` rows of an account: bearer lookup through the token cache, and the account's sessions.

The ``auth:token:{hash}`` entry is shared with the enterprise Go server, which reads and writes the
same key. A positive entry is trusted only when it states that the row has no grant (a required
``grant_id`` key set to null) and when the row was created; any other entry, the Go server's
included, is read from the database. Only rows with no grant are cached, so the cache never vouches for a grant.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, NotRequired, Protocol, override

import sqlalchemy as sa
from pydantic import TypeAdapter
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

from libs.datetime_utils import ensure_aware_utc, utc_now
from models.oauth import OAuthAccessToken, OAuthGrant
from repositories.oauth.grant_repository import live_grant, lock_grant, revoke_grant_rows
from repositories.oauth.token_cache import TOKEN_CACHE_KEY_FMT, TokenCacheClient, invalidate_oauth_token_cache
from services.account_ports import AccountSessionRepository
from services.authorization_server.contracts import StoredGrant, StoredToken, TokenLookup
from services.authorization_server.inner_token_service import InnerOAuthAccessTokenRecord
from services.entities.account_access_entities import AccountSessionRevocation, AccountSessionSnapshot

logger = logging.getLogger(__name__)

POSITIVE_TTL_SECONDS = 60
NEGATIVE_TTL_SECONDS = 10
# A token's uses within this window record its last use once.
USE_RECORD_INTERVAL_SECONDS = 300
_USE_RECORDED_KEY_FMT = "auth:token-used:{token_id}"
AUDIT_OAUTH_EXPIRED = "oauth.token_expired"
_NEGATIVE_ENTRY = "invalid"
_NEGATIVE_ENTRIES = (_NEGATIVE_ENTRY, _NEGATIVE_ENTRY.encode())


class TokenCache(TokenCacheClient, Protocol):
    """The Redis commands the bearer lookup uses."""

    def get(self, name: str, /) -> Any: ...

    def setex(self, name: str, time: int, value: str, /) -> Any: ...

    def set(self, name: str, value: str, /, *, ex: int, nx: bool) -> Any: ...


class _CachedRow(TypedDict):
    subject_email: str | None
    subject_issuer: str | None
    account_id: str | None
    client_id: NotRequired[str | None]
    token_id: str
    # Required: an entry written before it was cached is read as a miss.
    created_at: str
    expires_at: str | None
    # Required so an entry that does not state its grant binding (the enterprise Go server's, or
    # one written before grant-bound rows) fails validation and is read as a miss.
    grant_id: None


_CACHED_ROW_ADAPTER = TypeAdapter(_CachedRow)


def _to_cache(stored: StoredToken) -> _CachedRow:
    return {
        "subject_email": stored.subject_email,
        "subject_issuer": stored.subject_issuer,
        "account_id": stored.account_id,
        "client_id": stored.client_id,
        "token_id": stored.token_id,
        "created_at": stored.created_at.isoformat(),
        "expires_at": stored.expires_at.isoformat() if stored.expires_at else None,
        "grant_id": None,
    }


def _from_cache(data: _CachedRow) -> StoredToken:
    return StoredToken(
        token_id=str(uuid.UUID(data["token_id"])),
        prefix=None,
        account_id=str(uuid.UUID(data["account_id"])) if data["account_id"] else None,
        subject_email=data["subject_email"],
        subject_issuer=data["subject_issuer"],
        client_id=data.get("client_id"),
        created_at=datetime.fromisoformat(data["created_at"]),
        expires_at=datetime.fromisoformat(data["expires_at"]) if data["expires_at"] else None,
        grant=None,
    )


def _expired(expires_at: datetime | None, now: datetime) -> bool:
    """Whether ``expires_at`` has passed; None never expires."""
    if expires_at is None:
        return False
    return ensure_aware_utc(expires_at) <= now


def _stored_grant(grant: OAuthGrant) -> StoredGrant:
    return StoredGrant(
        grant_id=grant.id, resource=grant.resource, scopes=frozenset(grant.scope.split()), tenant_id=grant.tenant_id
    )


class SQLAlchemyOAuthAccessTokenRepository(TokenLookup, AccountSessionRepository):
    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        redis_client: TokenCache,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sessions = session_factory
        self._redis = redis_client
        self._now = clock

    @override
    def record_use(self, *, token_id: str, grant_id: str | None) -> None:
        # SET NX lets one request per window through to the database.
        if not self._redis.set(
            _USE_RECORDED_KEY_FMT.format(token_id=token_id), "1", ex=USE_RECORD_INTERVAL_SECONDS, nx=True
        ):
            return
        now = self._now()
        with self._sessions.begin() as session:
            # The grant's row before its bearer row, the order every writer of a grant keeps.
            if grant_id is not None:
                session.execute(
                    sa.update(OAuthGrant)
                    .where(OAuthGrant.id == grant_id)
                    .values(last_used_at=now)
                    .execution_options(synchronize_session=False)
                )
            session.execute(
                sa.update(OAuthAccessToken)
                .where(OAuthAccessToken.id == token_id)
                .values(last_used_at=now)
                .execution_options(synchronize_session=False)
            )

    @override
    def find_live(self, token_hash: str) -> StoredToken | None:
        raw = self._redis.get(self._cache_key(token_hash))
        if raw in _NEGATIVE_ENTRIES:
            return None
        cached = self._cache_get(raw)
        if cached is not None:
            # An entry outlives its row's expiry by up to its TTL; past it, the database decides.
            if not _expired(cached.expires_at, utc_now()):
                return cached
        stored = self._load(token_hash)
        if stored is None:
            return None
        if stored.grant is None:
            self._cache_set_positive(token_hash, stored)
        return stored

    @override
    def list_active(
        self,
        *,
        account_id: str,
        active_at: datetime,
        offset: int,
        limit: int,
    ) -> tuple[int, tuple[AccountSessionSnapshot, ...]]:
        predicates = (
            OAuthAccessToken.account_id == account_id,
            OAuthAccessToken.revoked_at.is_(None),
            OAuthAccessToken.token_hash.is_not(None),
            OAuthAccessToken.expires_at > active_at,
        )
        with self._sessions() as session:
            total = session.scalar(sa.select(sa.func.count()).select_from(OAuthAccessToken).where(*predicates)) or 0
            rows = session.scalars(
                sa.select(OAuthAccessToken)
                .where(*predicates)
                .order_by(OAuthAccessToken.created_at.desc(), OAuthAccessToken.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
            return total, tuple(_snapshot(row) for row in rows)

    @override
    def revoke(
        self,
        *,
        account_id: str,
        token_id: str,
        revoked_at: datetime,
    ) -> AccountSessionRevocation:
        with self._sessions.begin() as session:
            # A row's grant never changes, so it is read before any lock to take the grant's lock first.
            grant_id = session.scalar(sa.select(OAuthAccessToken.grant_id).where(OAuthAccessToken.id == token_id))
            if grant_id is not None:
                lock_grant(session, grant_id)
            row = session.execute(
                sa.select(
                    OAuthAccessToken.account_id,
                    OAuthAccessToken.token_hash,
                    OAuthAccessToken.grant_id,
                )
                .where(OAuthAccessToken.id == token_id)
                .with_for_update()
            ).one_or_none()
            if row is None or row.account_id != account_id:
                return AccountSessionRevocation(owned=False)
            if row.grant_id is not None:
                # A grant's bearer stands for its whole connection: revoking it here (the
                # account's single token list) ends the connection and its refresh tokens too. The
                # caller drops the returned hash from the token cache, as for any other row.
                revoke_grant_rows(session, row.grant_id, revoked_at=revoked_at)

            token_hash = row.token_hash
            if token_hash is not None:
                session.execute(
                    sa.update(OAuthAccessToken)
                    .where(
                        OAuthAccessToken.id == token_id,
                        OAuthAccessToken.account_id == account_id,
                        OAuthAccessToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=revoked_at, token_hash=None)
                )
            return AccountSessionRevocation(owned=True, token_hash=token_hash)

    def lookup_by_hash(self, token_hash: str) -> InnerOAuthAccessTokenRecord | None:
        """Find an unrevoked ``OAuthAccessToken`` by exact ``token_hash``, verifying parent grant liveness."""
        now = self._now()
        with self._sessions() as session:
            found = session.execute(
                sa.select(OAuthAccessToken, OAuthGrant, live_grant(now).label("grant_live"))
                .outerjoin(OAuthGrant, OAuthGrant.id == OAuthAccessToken.grant_id)
                .where(
                    OAuthAccessToken.token_hash == token_hash,
                    OAuthAccessToken.revoked_at.is_(None),
                )
            ).one_or_none()
            if found is None:
                return None
            row, grant, grant_live = found._tuple()
            if row.grant_id is not None and (grant is None or not grant_live):
                return None
            return InnerOAuthAccessTokenRecord(
                id=row.id,
                subject_email=row.subject_email,
                subject_issuer=row.subject_issuer,
                account_id=row.account_id,
                client_id=row.client_id,
                device_label=row.device_label,
                prefix=row.prefix,
                expires_at=row.expires_at,
                last_used_at=row.last_used_at,
                created_at=row.created_at,
            )

    def revoke_by_id(self, token_id: str) -> bool:
        """Atomically revoke an active ``OAuthAccessToken`` (and its parent ``OAuthGrant`` if any)."""
        now = self._now()
        hashes_to_invalidate: set[str] = set()
        revoked = False
        with self._sessions.begin() as session:
            # Lock the grant before the bearer row, matching ``revoke`` and ``record_use``.
            grant_id = session.scalar(sa.select(OAuthAccessToken.grant_id).where(OAuthAccessToken.id == token_id))
            if grant_id is not None:
                lock_grant(session, grant_id)
            row = session.execute(
                sa.select(OAuthAccessToken.token_hash, OAuthAccessToken.grant_id)
                .where(
                    OAuthAccessToken.id == token_id,
                    OAuthAccessToken.revoked_at.is_(None),
                )
                .with_for_update()
            ).one_or_none()
            if row is None:
                return False
            if row.token_hash is not None:
                hashes_to_invalidate.add(row.token_hash)
            if row.grant_id is not None:
                grant_rev = revoke_grant_rows(session, row.grant_id, revoked_at=now)
                hashes_to_invalidate.update(grant_rev.token_hashes)
                revoked = True
            else:
                result = session.execute(
                    sa.update(OAuthAccessToken)
                    .where(
                        OAuthAccessToken.id == token_id,
                        OAuthAccessToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=now, token_hash=None)
                )
                revoked = isinstance(result, CursorResult) and (result.rowcount or 0) > 0
        if revoked:
            for token_hash in hashes_to_invalidate:
                invalidate_oauth_token_cache(self._redis, token_hash)
        return revoked

    def _load(self, token_hash: str) -> StoredToken | None:
        now = utc_now()
        with self._sessions() as session:
            found = session.execute(
                sa.select(OAuthAccessToken, OAuthGrant, live_grant(now).label("grant_live"))
                .outerjoin(OAuthGrant, OAuthGrant.id == OAuthAccessToken.grant_id)
                .where(OAuthAccessToken.token_hash == token_hash, OAuthAccessToken.revoked_at.is_(None))
            ).one_or_none()
            if found is None:
                self._cache_set_negative(token_hash)
                return None
            row, grant, grant_live = found._tuple()
            expires_at = ensure_aware_utc(row.expires_at)
            if _expired(expires_at, now):
                self._hard_expire(session, row.id, token_hash)
                return None
            if row.grant_id is not None:
                if grant is None or not grant_live:
                    return None
            return StoredToken(
                token_id=row.id,
                prefix=row.prefix,
                account_id=row.account_id,
                subject_email=row.subject_email,
                subject_issuer=row.subject_issuer,
                client_id=row.client_id,
                created_at=ensure_aware_utc(row.created_at),
                expires_at=expires_at,
                grant=None if grant is None else _stored_grant(grant),
            )

    def _hard_expire(self, session: Session, row_id: str, token_hash: str) -> None:
        """Atomic CAS: only the worker that flips revoked_at emits audit; replays are idempotent.

        It matches the hash it read too: a grant's bearer row is rotated in place, so a refresh that commits
        between the read and this update leaves a new, live token that no stale read may retire.
        """
        result = session.execute(
            sa.update(OAuthAccessToken)
            .where(
                OAuthAccessToken.id == row_id,
                OAuthAccessToken.token_hash == token_hash,
                OAuthAccessToken.revoked_at.is_(None),
            )
            .values(revoked_at=utc_now(), token_hash=None)
        )
        session.commit()
        if isinstance(result, CursorResult) and result.rowcount == 1:
            logger.warning(
                "audit: %s token_id=%s",
                AUDIT_OAUTH_EXPIRED,
                row_id,
                extra={"audit": True, "token_id": str(row_id)},
            )
        self._cache_set_negative(token_hash)

    @staticmethod
    def _cache_key(token_hash: str) -> str:
        return TOKEN_CACHE_KEY_FMT.format(hash=token_hash)

    @staticmethod
    def _cache_get(raw: str | bytes | bytearray | None) -> StoredToken | None:
        if raw is None:
            return None
        try:
            return _from_cache(_CACHED_ROW_ADAPTER.validate_json(raw, strict=True))
        except (ValueError, KeyError):
            logger.debug("auth:token cache entry does not state its grant or is malformed; reading the row")
            return None

    def _cache_set_positive(self, token_hash: str, stored: StoredToken) -> None:
        self._redis.setex(self._cache_key(token_hash), POSITIVE_TTL_SECONDS, json.dumps(_to_cache(stored)))

    def _cache_set_negative(self, token_hash: str) -> None:
        self._redis.setex(self._cache_key(token_hash), NEGATIVE_TTL_SECONDS, _NEGATIVE_ENTRY)


def _snapshot(row: OAuthAccessToken) -> AccountSessionSnapshot:
    return AccountSessionSnapshot(
        id=row.id,
        prefix=row.prefix,
        client_id=row.client_id,
        device_label=row.device_label,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        expires_at=row.expires_at,
    )

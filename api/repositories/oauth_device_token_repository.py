"""SQLAlchemy persistence adapter for OAuth device tokens and sessions."""

import logging
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import TOKEN_CACHE_KEY_FMT
from extensions.ext_redis import RedisClientWrapper
from libs.uuid_utils import uuidv7
from models.oauth import OAuthAccessToken
from services.oauth_device_contracts import (
    OAuthDeviceSession,
    OAuthDeviceSessionPage,
    OAuthDeviceTokenRotation,
    OAuthDeviceTokenRowState,
    OAuthDeviceTokenWrite,
)

logger = logging.getLogger(__name__)


def _row_state(row: OAuthAccessToken) -> OAuthDeviceTokenRowState:
    return OAuthDeviceTokenRowState(
        id=row.id,
        subject_email=row.subject_email,
        subject_issuer=row.subject_issuer,
        prefix=row.prefix,
        token_hash=row.token_hash,
        account_id=row.account_id,
        expires_at=row.expires_at,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
    )


class SQLAlchemyOAuthDeviceTokenRepository:
    def __init__(self, *, session_factory: sessionmaker[Session], redis: RedisClientWrapper) -> None:
        self._session_factory = session_factory
        self._redis = redis

    def rotate_token(self, token: OAuthDeviceTokenWrite) -> OAuthDeviceTokenRotation:
        """Mint ``token`` as the device's one live token, reusing the device's row when it has one.

        A device is ``(subject_email, subject_issuer, client_id, device_label)``. On MySQL its
        unique index has no ``revoked_at IS NULL`` condition, so a revoked row keeps holding the
        key and a second row for the device would be a duplicate. The device's row (live first,
        else a revoked one) is therefore overwritten in place under a new id; a device with no row
        gets a new one. The new id keeps every login distinct: an old id in an audit log or an
        in-flight expiry never matches the new token. The incoming identity is written too, because
        a case-insensitive MySQL collation can match a row whose email or issuer is spelled
        differently. Rows that carry a ``grant_id`` belong to the authorization server and are never
        reused.

        Pre: the caller holds the device's approval guard, which serialises a device's first insert.
        Post: exactly one live device-flow row for the device, carrying ``token``; the previous
        token's row is gone from the database lookup and its cache entry is deleted, though a
        resolver that read it just before may still serve it from cache for up to the positive
        cache TTL. If deleting that cache entry fails, the row is written back as it was and the
        error is raised.
        """
        with self._session_factory() as session:
            row = session.scalar(
                select(OAuthAccessToken)
                .where(
                    OAuthAccessToken.subject_email == token.subject_email,
                    OAuthAccessToken.subject_issuer == token.subject_issuer,
                    OAuthAccessToken.client_id == token.client_id,
                    OAuthAccessToken.device_label == token.device_label,
                    OAuthAccessToken.grant_id.is_(None),
                )
                .order_by(OAuthAccessToken.revoked_at.is_not(None))
                .limit(1)
                .with_for_update()
            )
            if row is None:
                record = OAuthAccessToken(
                    subject_email=token.subject_email,
                    subject_issuer=token.subject_issuer,
                    account_id=token.account_id,
                    client_id=token.client_id,
                    device_label=token.device_label,
                    prefix=token.prefix,
                    token_hash=token.token_hash,
                    expires_at=token.expires_at,
                )
                session.add(record)
                session.flush()
                rotation = OAuthDeviceTokenRotation(token_id=record.id, replaced=None)
            else:
                rotation = OAuthDeviceTokenRotation(token_id=str(uuidv7()), replaced=_row_state(row))
                session.execute(
                    update(OAuthAccessToken)
                    .where(OAuthAccessToken.id == row.id)
                    .values(
                        id=rotation.token_id,
                        subject_email=token.subject_email,
                        subject_issuer=token.subject_issuer,
                        account_id=token.account_id,
                        prefix=token.prefix,
                        token_hash=token.token_hash,
                        expires_at=token.expires_at,
                        created_at=datetime.now(UTC),
                        last_used_at=None,
                        revoked_at=None,
                    )
                )
            session.commit()

        if rotation.replaced is not None and rotation.replaced.token_hash:
            try:
                self._redis.delete(TOKEN_CACHE_KEY_FMT.format(hash=rotation.replaced.token_hash))
            except Exception:
                self.rollback_rotation(rotation)
                raise
        return rotation

    def rollback_rotation(self, rotation: OAuthDeviceTokenRotation) -> bool:
        """Undo ``rotation`` while its token is still the device's live token.

        Pre: ``rotation`` came from ``rotate_token``.
        Post on True: the minted token no longer authenticates; a new row is deleted and a reused
        row holds its previous values again, live or revoked as it was. Both tokens' cache entries
        are cleared on a best-effort basis.
        Post on False: nothing changed, because a later rotation, a revoke or an expiry already
        replaced the minted token; restoring the old row then would bring back a token the device
        no longer holds.
        """
        with self._session_factory() as session:
            current = session.scalar(
                select(OAuthAccessToken)
                .where(
                    OAuthAccessToken.id == rotation.token_id,
                    OAuthAccessToken.revoked_at.is_(None),
                )
                .with_for_update()
            )
            if current is None:
                return False

            new_hash = current.token_hash
            previous = rotation.replaced
            if previous is None:
                session.delete(current)
            else:
                session.execute(
                    update(OAuthAccessToken)
                    .where(OAuthAccessToken.id == rotation.token_id)
                    .values(
                        id=previous.id,
                        subject_email=previous.subject_email,
                        subject_issuer=previous.subject_issuer,
                        account_id=previous.account_id,
                        prefix=previous.prefix,
                        token_hash=previous.token_hash,
                        expires_at=previous.expires_at,
                        created_at=previous.created_at,
                        last_used_at=previous.last_used_at,
                        revoked_at=previous.revoked_at,
                    )
                )
            session.commit()

        cache_keys = [
            TOKEN_CACHE_KEY_FMT.format(hash=token_hash)
            for token_hash in (new_hash, previous.token_hash if previous is not None else None)
            if token_hash
        ]
        if cache_keys:
            try:
                self._redis.delete(*cache_keys)
            except Exception:
                logger.exception("failed to invalidate rolled-back OAuth token caches")
        return True

    def is_live(self, *, token_id: str, token_hash: str) -> bool:
        """Whether ``token_id`` is still the live, unexpired token with ``token_hash``.

        Reads the database, not the bearer cache, so a token replaced by a later rotation is
        reported dead at once. Pure read; no side effects.
        """
        with self._session_factory() as session:
            found = session.scalar(
                select(OAuthAccessToken.id).where(
                    OAuthAccessToken.id == token_id,
                    OAuthAccessToken.token_hash == token_hash,
                    OAuthAccessToken.revoked_at.is_(None),
                    OAuthAccessToken.expires_at > datetime.now(UTC),
                )
            )
        return found is not None

    def list_account_sessions(
        self,
        *,
        account_id: str,
        page: int,
        limit: int,
    ) -> OAuthDeviceSessionPage:
        now = datetime.now(UTC)
        filters = (
            OAuthAccessToken.account_id == account_id,
            OAuthAccessToken.revoked_at.is_(None),
            OAuthAccessToken.token_hash.is_not(None),
            OAuthAccessToken.expires_at > now,
        )
        with self._session_factory() as session:
            total = session.scalar(select(func.count()).select_from(OAuthAccessToken).where(*filters)) or 0
            records = session.scalars(
                select(OAuthAccessToken)
                .where(*filters)
                .order_by(OAuthAccessToken.created_at.desc())
                .offset((page - 1) * limit)
                .limit(limit)
            ).all()

        return OAuthDeviceSessionPage(
            page=page,
            limit=limit,
            total=total,
            items=tuple(
                OAuthDeviceSession(
                    id=record.id,
                    prefix=record.prefix,
                    client_id=record.client_id,
                    device_label=record.device_label,
                    created_at=record.created_at,
                    last_used_at=record.last_used_at,
                    expires_at=record.expires_at,
                )
                for record in records
            ),
        )

    def revoke_account_session(self, *, account_id: str, token_id: str) -> bool:
        old_hash: str | None
        with self._session_factory() as session:
            prior = session.execute(
                select(OAuthAccessToken.id, OAuthAccessToken.token_hash)
                .where(
                    OAuthAccessToken.id == token_id,
                    OAuthAccessToken.account_id == account_id,
                    OAuthAccessToken.revoked_at.is_(None),
                )
                .with_for_update()
            ).first()
            if prior is None:
                return False

            old_hash = prior.token_hash
            session.execute(
                update(OAuthAccessToken)
                .where(
                    OAuthAccessToken.id == prior.id,
                    OAuthAccessToken.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(UTC), token_hash=None)
            )
            session.commit()

        if old_hash:
            self._redis.delete(TOKEN_CACHE_KEY_FMT.format(hash=old_hash))
        return True

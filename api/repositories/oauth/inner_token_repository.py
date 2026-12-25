"""SQLAlchemy inner repository for OAuth access tokens (parallel to access_token_repository)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from libs.datetime_utils import utc_now
from models.oauth import OAuthAccessToken
from services.authorization_server.inner_token_service import InnerOAuthAccessTokenRecord


def _to_record(row: OAuthAccessToken) -> InnerOAuthAccessTokenRecord:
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


def _rowcount(result: Any) -> int:
    if isinstance(result, CursorResult):
        return max(int(result.rowcount or 0), 0)
    return 0


class SQLAlchemyInnerOAuthTokenRepository:
    """SQLAlchemy implementation of ``InnerOAuthTokenRepository``."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._clock = clock

    def lookup_by_hash(self, token_hash: str) -> InnerOAuthAccessTokenRecord | None:
        """Find an unrevoked ``OAuthAccessToken`` by exact ``token_hash``."""
        with self._session_factory() as session:
            row = session.scalar(
                select(OAuthAccessToken).where(
                    OAuthAccessToken.token_hash == token_hash,
                    OAuthAccessToken.revoked_at.is_(None),
                )
            )
            return None if row is None else _to_record(row)

    def revoke(self, token_id: str) -> bool:
        """Atomically mark an unrevoked ``OAuthAccessToken`` revoked and clear its ``token_hash``."""
        now = self._clock()
        with self._session_factory.begin() as session:
            result = session.execute(
                update(OAuthAccessToken)
                .where(
                    OAuthAccessToken.id == token_id,
                    OAuthAccessToken.revoked_at.is_(None),
                )
                .values(revoked_at=now, token_hash=None)
            )
            return _rowcount(result) > 0

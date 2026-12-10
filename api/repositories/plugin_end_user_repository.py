"""Tenant-scoped identity resolution for trusted plugin callers."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.enums import DEFAULT_END_USER_SESSION_ID, EndUserType
from models.model import EndUser


def resolve_plugin_end_user_in_session(session: Session, *, tenant_id: str, user_id: str | None) -> EndUser:
    """Resolve an untrusted plugin user id as an EndUser in the caller's tenant.

    None or an empty user id selects the anonymous session. Non-anonymous UUIDs
    first match the tenant's EndUser primary key, then fall back to session id;
    text ids match session id only. If no row exists, flush a new EndUser in
    the caller-owned transaction. The caller commits or rolls back and handles
    database failures.
    """
    if not user_id:
        user_id = DEFAULT_END_USER_SESSION_ID
    is_anonymous = user_id == DEFAULT_END_USER_SESSION_ID
    user_model = None

    if is_anonymous:
        user_model = session.scalar(
            select(EndUser)
            .where(
                EndUser.session_id == user_id,
                EndUser.tenant_id == tenant_id,
            )
            .limit(1)
        )
    else:
        # Try id first (preserves the original "explicit end-user
        # id → that specific user" semantics for callers that pass
        # a known EndUser.id). Fall back to session_id so daemon-
        # supplied session UUIDs dedup against the row created on
        # the first Reverse Invocation call — without this, an
        # id-only lookup never matched (create writes user_id to
        # session_id, id is auto-generated) and a fresh EndUser
        # was created per call, breaking multi-turn chat
        # continuation (see #36736).
        if _is_uuid(user_id):
            user_model = session.scalar(
                select(EndUser)
                .where(
                    EndUser.id == user_id,
                    EndUser.tenant_id == tenant_id,
                )
                .limit(1)
            )
        if user_model is None:
            user_model = session.scalar(
                select(EndUser)
                .where(
                    EndUser.session_id == user_id,
                    EndUser.tenant_id == tenant_id,
                )
                .limit(1)
            )

    if not user_model:
        user_model = EndUser(
            tenant_id=tenant_id,
            type=EndUserType.SERVICE_API,
            _is_anonymous=is_anonymous,
            session_id=user_id,
        )
        session.add(user_model)
        session.flush()
        session.refresh(user_model)
    return user_model


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
    except ValueError:
        return False
    return True


class PluginEndUserRepository:
    """Resolve plugin end-user ids without exposing persistence models or sessions."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sessions = session_factory

    def resolve_id(self, tenant_id: str, user_id: str | None) -> str:
        """Return the tenant's resolved EndUser id after any new row commits.

        On failure, roll back the transaction and preserve the legacy plugin
        identity error; missing or empty user ids resolve the anonymous session.
        """
        try:
            with self._sessions.begin() as session:
                return resolve_plugin_end_user_in_session(session, tenant_id=tenant_id, user_id=user_id).id
        except Exception as exc:
            raise ValueError("user not found") from exc

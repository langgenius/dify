"""SQLAlchemy inner repository for end users (parallel to app_scoped_end_user_repository)."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.enums import EndUserType
from models.model import App, EndUser
from repositories.inner_query_helpers import chunked_in
from services.app.inner_end_user_service import (
    InnerEndUserAppNotFoundError,
    InnerEndUserGetOrCreateInput,
    InnerEndUserRecord,
)


def _to_record(row: EndUser) -> InnerEndUserRecord:
    return InnerEndUserRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        app_id=row.app_id,
        type=str(row.type),
        external_user_id=row.external_user_id,
        name=row.name,
        is_anonymous=row._is_anonymous,
        session_id=row.session_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _find_end_user(session: Session, data: InnerEndUserGetOrCreateInput) -> EndUser | None:
    return session.scalar(
        select(EndUser)
        .where(
            EndUser.tenant_id == data.tenant_id,
            EndUser.app_id == data.app_id,
            EndUser.type == EndUserType(data.type),
            EndUser.session_id == data.session_id,
        )
        .order_by(EndUser.created_at.asc(), EndUser.id.asc())
        .limit(1)
    )


class SQLAlchemyInnerEndUserRepository:
    """SQLAlchemy implementation of ``InnerEndUserRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get(self, end_user_id: str) -> InnerEndUserRecord | None:
        """Fetch one end user by primary key."""
        with self._session_factory() as session:
            row = session.get(EndUser, end_user_id)
            return None if row is None else _to_record(row)

    def batch_get(self, ids: Sequence[str]) -> tuple[InnerEndUserRecord, ...]:
        """Batch-fetch end users by primary keys."""
        with self._session_factory() as session:
            rows = session.scalars(select(EndUser).where(chunked_in(EndUser.id, ids))).all()
            return tuple(_to_record(row) for row in rows)

    def get_or_create(self, data: InnerEndUserGetOrCreateInput) -> tuple[InnerEndUserRecord, bool]:
        """Find or atomically create an end user serialized by locking the parent ``apps`` row.

        Preconditions:
            ``data.type`` is a valid ``EndUserType`` and ``(data.app_id, data.tenant_id)`` exists.
        Postconditions:
            Returns ``(record, created)`` without creating duplicates under concurrent calls;
            raises ``InnerEndUserAppNotFoundError`` when the app is absent.
        """
        with self._session_factory() as session:
            existing = _find_end_user(session, data)
            if existing is not None:
                return (_to_record(existing), False)

        with self._session_factory.begin() as session:
            locked_app_id = session.scalar(
                select(App.id).where(App.id == data.app_id, App.tenant_id == data.tenant_id).with_for_update()
            )
            if locked_app_id is None:
                raise InnerEndUserAppNotFoundError("app not found")

            existing = _find_end_user(session, data)
            if existing is not None:
                return (_to_record(existing), False)

            end_user = EndUser(
                tenant_id=data.tenant_id,
                app_id=data.app_id,
                type=EndUserType(data.type),
                session_id=data.session_id,
                name=data.name,
                external_user_id=data.external_user_id,
                _is_anonymous=data.is_anonymous,
            )
            session.add(end_user)
            session.flush()
            session.refresh(end_user)
            return (_to_record(end_user), True)

"""SQLAlchemy inner query repository for the account domain (parallel to user-facing repository)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account, TenantAccountJoin
from repositories.inner_query_helpers import chunked_in, chunked_not_in, icontains, order_by
from services.account.inner_query_service import (
    AccountSortField,
    InnerAccountRecord,
    InnerAccountSearchParams,
)
from services.inner_query_types import PageResult


def _to_record(row: Account) -> InnerAccountRecord:
    return InnerAccountRecord(
        id=row.id,
        name=row.name,
        email=row.email,
        normalized_email=row.normalized_email,
        avatar=row.avatar,
        interface_language=row.interface_language,
        interface_theme=row.interface_theme,
        timezone=row.timezone,
        status=str(row.status),
        last_login_at=row.last_login_at,
        last_login_ip=row.last_login_ip,
        last_active_at=row.last_active_at,
        initialized_at=row.initialized_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SQLAlchemyInnerAccountQueryRepository:
    """SQLAlchemy implementation of ``InnerAccountQueryRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def search(self, params: InnerAccountSearchParams) -> PageResult[InnerAccountRecord]:
        """Search accounts matching ``params`` with deterministic ordering.

        Preconditions:
            ``params.offset >= 0`` and ``params.limit >= 1``.
        Postconditions:
            Returns a ``PageResult`` of ``InnerAccountRecord`` without mutating persistence.
        """
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(Account.id, params.id_in))
        if params.id_not_in is not None:
            conditions.append(chunked_not_in(Account.id, params.id_not_in))
        if params.email is not None:
            conditions.append(Account.email == params.email)
        if params.email_match is not None:
            normalized = params.email_match.strip().lower()
            conditions.append(
                or_(
                    Account.email == params.email_match,
                    Account.normalized_email == normalized,
                    and_(Account.normalized_email.is_(None), func.lower(Account.email) == normalized),
                )
            )
        if params.email_icontains is not None:
            conditions.append(icontains(Account.email, params.email_icontains))
        if params.name_icontains is not None:
            conditions.append(icontains(Account.name, params.name_icontains))
        if params.keyword is not None:
            conditions.append(
                or_(
                    icontains(Account.name, params.keyword),
                    icontains(Account.email, params.keyword),
                )
            )
        if params.status is not None:
            conditions.append(Account.status == params.status)
        if params.workspace_id is not None:
            conditions.append(
                exists(
                    select(TenantAccountJoin.id).where(
                        TenantAccountJoin.tenant_id == params.workspace_id,
                        TenantAccountJoin.account_id == Account.id,
                    )
                )
            )

        sort_columns: dict[AccountSortField, Any] = {
            AccountSortField.CREATED_AT: Account.created_at,
            AccountSortField.ID: Account.id,
            AccountSortField.NAME: Account.name,
            AccountSortField.EMAIL: Account.email,
        }
        order_exprs = order_by(sort_columns[params.sort_by], Account.id, params.sort_order)

        with self._session_factory() as session:
            total: int | None = None
            if params.include_count:
                total = int(session.scalar(select(func.count(Account.id)).where(*conditions)) or 0)
            rows = session.scalars(
                select(Account).where(*conditions).order_by(*order_exprs).offset(params.offset).limit(params.limit)
            ).all()
            items = tuple(_to_record(row) for row in rows)
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def batch_get(self, ids: Sequence[str]) -> tuple[InnerAccountRecord, ...]:
        """Fetch accounts matching ``ids`` using chunked ``IN`` queries."""
        with self._session_factory() as session:
            rows = session.scalars(select(Account).where(chunked_in(Account.id, ids))).all()
            return tuple(_to_record(row) for row in rows)

    def get(self, account_id: str) -> InnerAccountRecord | None:
        """Fetch one account by primary key."""
        with self._session_factory() as session:
            row = session.get(Account, account_id)
            return None if row is None else _to_record(row)

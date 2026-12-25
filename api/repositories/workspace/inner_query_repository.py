"""SQLAlchemy inner query repository for the workspace domain (parallel to workspace_repository)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Tenant, TenantAccountJoin
from repositories.inner_query_helpers import chunked_in, icontains, order_by
from services.inner_query_types import PageResult
from services.workspace.inner_query_service import (
    InnerWorkspaceMemberRecord,
    InnerWorkspaceMemberSearchParams,
    InnerWorkspaceRecord,
    InnerWorkspaceSearchParams,
    WorkspaceMemberSortField,
    WorkspaceSortField,
)


def _to_workspace_record(row: Tenant) -> InnerWorkspaceRecord:
    return InnerWorkspaceRecord(
        id=row.id,
        name=row.name,
        plan=row.plan,
        status=str(row.status),
        custom_config=row.custom_config,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_member_record(row: TenantAccountJoin) -> InnerWorkspaceMemberRecord:
    return InnerWorkspaceMemberRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        account_id=row.account_id,
        role=str(row.role),
        current=row.current,
        invited_by=row.invited_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SQLAlchemyInnerWorkspaceQueryRepository:
    """SQLAlchemy implementation of ``InnerWorkspaceQueryRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def search_workspaces(self, params: InnerWorkspaceSearchParams) -> PageResult[InnerWorkspaceRecord]:
        """Search workspaces matching ``params`` with deterministic ordering."""
        conditions: list[ColumnElement[bool]] = []
        if params.id_in is not None:
            conditions.append(chunked_in(Tenant.id, params.id_in))
        if params.name is not None:
            conditions.append(Tenant.name == params.name)
        if params.name_ieq is not None:
            conditions.append(func.lower(Tenant.name) == params.name_ieq.lower())
        if params.name_icontains is not None:
            conditions.append(icontains(Tenant.name, params.name_icontains))
        if params.status is not None:
            conditions.append(Tenant.status == params.status)
        if params.created_at_gte is not None:
            conditions.append(Tenant.created_at >= params.created_at_gte)

        sort_columns: dict[WorkspaceSortField, Any] = {
            WorkspaceSortField.CREATED_AT: Tenant.created_at,
            WorkspaceSortField.NAME: Tenant.name,
            WorkspaceSortField.ID: Tenant.id,
        }
        order_exprs = order_by(sort_columns[params.sort_by], Tenant.id, params.sort_order)

        with self._session_factory() as session:
            total: int | None = None
            if params.include_count:
                total = int(session.scalar(select(func.count(Tenant.id)).where(*conditions)) or 0)
            rows = session.scalars(
                select(Tenant).where(*conditions).order_by(*order_exprs).offset(params.offset).limit(params.limit)
            ).all()
            items = tuple(_to_workspace_record(row) for row in rows)
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

    def batch_get_workspaces(self, ids: Sequence[str]) -> tuple[InnerWorkspaceRecord, ...]:
        """Fetch workspaces matching ``ids``."""
        with self._session_factory() as session:
            rows = session.scalars(select(Tenant).where(chunked_in(Tenant.id, ids))).all()
            return tuple(_to_workspace_record(row) for row in rows)

    def get_workspace(self, workspace_id: str) -> InnerWorkspaceRecord | None:
        """Fetch one workspace by primary key."""
        with self._session_factory() as session:
            row = session.get(Tenant, workspace_id)
            return None if row is None else _to_workspace_record(row)

    def search_members(self, params: InnerWorkspaceMemberSearchParams) -> PageResult[InnerWorkspaceMemberRecord]:
        """Search workspace memberships matching ``params``."""
        conditions: list[ColumnElement[bool]] = []
        if params.workspace_id_in is not None:
            conditions.append(chunked_in(TenantAccountJoin.tenant_id, params.workspace_id_in))
        if params.account_id_in is not None:
            conditions.append(chunked_in(TenantAccountJoin.account_id, params.account_id_in))
        if params.role is not None:
            conditions.append(TenantAccountJoin.role == params.role)
        if params.invited_by is not None:
            conditions.append(TenantAccountJoin.invited_by == params.invited_by)
        if params.current is not None:
            conditions.append(TenantAccountJoin.current.is_(params.current))

        sort_columns: dict[WorkspaceMemberSortField, Any] = {
            WorkspaceMemberSortField.CREATED_AT: TenantAccountJoin.created_at,
            WorkspaceMemberSortField.ID: TenantAccountJoin.id,
        }
        order_exprs = order_by(sort_columns[params.sort_by], TenantAccountJoin.id, params.sort_order)

        with self._session_factory() as session:
            total: int | None = None
            if params.include_count:
                total = int(session.scalar(select(func.count(TenantAccountJoin.id)).where(*conditions)) or 0)
            rows = session.scalars(
                select(TenantAccountJoin)
                .where(*conditions)
                .order_by(*order_exprs)
                .offset(params.offset)
                .limit(params.limit)
            ).all()
            items = tuple(_to_member_record(row) for row in rows)
        return PageResult(items=items, total=total, offset=params.offset, limit=params.limit)

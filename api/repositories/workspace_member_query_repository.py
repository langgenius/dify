"""Database repository for the workspace-member read model."""

from typing import override

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Account, TenantAccountJoin
from services.workspace_member_query_service import WorkspaceMemberQuery, WorkspaceMemberRecord


class WorkspaceMemberQueryRepository(WorkspaceMemberQuery):
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def list_for_workspace(self, workspace_id: str) -> tuple[WorkspaceMemberRecord, ...]:
        return self._read(workspace_id)[0]

    @override
    def member_page(
        self, workspace_id: str, *, page: int, limit: int, keyword: str
    ) -> tuple[tuple[WorkspaceMemberRecord, ...], int]:
        return self._read(workspace_id, offset=(page - 1) * limit, limit=limit, keyword=keyword)

    def _read(
        self, workspace_id: str, *, offset: int = 0, limit: int | None = None, keyword: str = ""
    ) -> tuple[tuple[WorkspaceMemberRecord, ...], int]:
        stmt = (
            select(
                Account.id,
                Account.name,
                Account.email,
                Account.avatar,
                Account.last_login_at,
                Account.last_active_at,
                Account.created_at,
                Account.status,
                TenantAccountJoin.role,
            )
            .select_from(Account)
            .join(TenantAccountJoin, TenantAccountJoin.account_id == Account.id)
            .where(TenantAccountJoin.tenant_id == workspace_id)
        )

        if keyword:
            stmt = stmt.where(
                or_(Account.name.icontains(keyword, autoescape=True), Account.email.icontains(keyword, autoescape=True))
            )

        with self._session_factory() as session:
            total = 0
            if limit is not None:
                total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
                stmt = stmt.order_by(Account.name, Account.id).offset(offset).limit(limit)
            rows = session.execute(stmt).all()
            records = tuple(
                WorkspaceMemberRecord(
                    id=account_id,
                    name=name,
                    email=email,
                    avatar=avatar,
                    last_login_at=last_login_at,
                    last_active_at=last_active_at,
                    created_at=created_at,
                    status=status.value,
                    legacy_role=legacy_role.value,
                )
                for (
                    account_id,
                    name,
                    email,
                    avatar,
                    last_login_at,
                    last_active_at,
                    created_at,
                    status,
                    legacy_role,
                ) in rows
            )

        return records, total

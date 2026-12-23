"""Verify member removal seat transfer ordering against the PostgreSQL workspace lock used by Billing."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from enums.account import TenantAccountJoinStatus, TenantAccountRole
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin
from repositories.workspace.workspace_repository import WorkspaceMemberRemovalRepository, _lock_workspace_row
from services.workspace.contracts import WorkspaceMemberRemoval


@pytest.mark.parametrize("upgrade", [True, False])
def test_member_removal_reads_membership_status_after_concurrent_plan_change(
    db_session_with_containers: Session,
    upgrade: bool,
) -> None:
    engine = db_session_with_containers.get_bind()
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    tenant = Tenant(name="Workspace")
    owner = Account(name="Owner", email=f"owner-{uuid4()}@example.com", status=AccountStatus.ACTIVE)
    target = Account(name="Target", email=f"target-{uuid4()}@example.com", status=AccountStatus.ACTIVE)
    candidate = Account(name="Candidate", email=f"cand-{uuid4()}@example.com", status=AccountStatus.ACTIVE)
    candidate.last_active_at = datetime(2026, 1, 20)
    with sessions.begin() as session:
        session.add_all([tenant, owner, target, candidate])
        session.flush()
        session.add_all(
            [
                TenantAccountJoin(tenant_id=tenant.id, account_id=owner.id, role=TenantAccountRole.OWNER),
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=target.id,
                    role=TenantAccountRole.NORMAL,
                    status=TenantAccountJoinStatus.DISABLED if upgrade else TenantAccountJoinStatus.ACTIVE,
                ),
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=candidate.id,
                    role=TenantAccountRole.EDITOR,
                    status=TenantAccountJoinStatus.DISABLED,
                ),
            ]
        )

    def remove_target() -> WorkspaceMemberRemoval:
        """Attempt removal while Billing holds the workspace lock."""
        with sessions.begin() as session:
            return WorkspaceMemberRemovalRepository(session).remove_member(
                workspace_id=tenant.id,
                account_id=target.id,
                actor_account_id=owner.id,
                require_privileged_operator=True,
                backfill=True,
            )

    waiting = Event()

    def observe_lock(_conn: object, _cursor: object, sql: str, *_args: object) -> None:
        if "FROM tenants" in sql and "FOR UPDATE" in sql:
            waiting.set()

    event.listen(engine, "before_cursor_execute", observe_lock)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with sessions.begin() as billing:
                _lock_workspace_row(billing, workspace_id=tenant.id)
                target_join = billing.scalar(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.tenant_id == tenant.id,
                        TenantAccountJoin.account_id == target.id,
                    )
                )
                assert target_join is not None
                target_join.status = TenantAccountJoinStatus.ACTIVE if upgrade else TenantAccountJoinStatus.DISABLED
                billing.flush()
                waiting.clear()
                pending = pool.submit(remove_target)
                assert waiting.wait(timeout=10)
            assert pending.result(timeout=10).account_id == target.id
    finally:
        event.remove(engine, "before_cursor_execute", observe_lock)

    with sessions() as session:
        assert (
            session.scalar(
                select(TenantAccountJoin).where(
                    TenantAccountJoin.tenant_id == tenant.id,
                    TenantAccountJoin.account_id == target.id,
                )
            )
            is None
        )
        candidate_join = session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == tenant.id,
                TenantAccountJoin.account_id == candidate.id,
            )
        )
        assert candidate_join is not None
        assert candidate_join.status == (
            TenantAccountJoinStatus.ACTIVE if upgrade else TenantAccountJoinStatus.DISABLED
        )
        assert candidate_join.role == TenantAccountRole.EDITOR

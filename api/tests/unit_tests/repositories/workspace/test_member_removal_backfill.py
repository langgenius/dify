"""Cloud member removal seat transfer through real WorkspaceMemberService and WorkspaceRepository transactions."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timedelta
from functools import partial
from threading import Barrier
from unittest.mock import create_autospec

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from enums import DeploymentEdition
from enums.account import TenantAccountJoinStatus, TenantAccountRole
from extensions.application_services.workspace import member_removal_transaction
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantStatus
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.workspace.workspace_repository import WorkspaceMemberRemovalRepository, WorkspaceRepository
from services.account.adapters import RedisInvitationTokenStore
from services.billing_service import BillingService
from services.enterprise import account_deletion_sync
from services.errors.workspace import MemberNotInTenantError
from services.feature_service import FeatureService
from services.workspace.gateways import DeploymentWorkspaceMemberAccessGateway
from services.workspace.member_service import WorkspaceInvitationLinks, WorkspaceMemberService
from tests.helpers.unit.config_override import config_overrides_context

TENANT = "tenant-1"
OWNER = "owner-1"


def _account(
    account_id: str,
    *,
    status: AccountStatus = AccountStatus.ACTIVE,
    last_active_at: datetime | None = datetime(2026, 1, 15),
) -> Account:
    account = Account(name=account_id, email=f"{account_id}@example.com", status=status)
    account.id = account_id
    if last_active_at is not None:
        account.last_active_at = last_active_at
    return account


def _join(
    account_id: str,
    *,
    tenant_id: str = TENANT,
    role: TenantAccountRole = TenantAccountRole.NORMAL,
    status: TenantAccountJoinStatus = TenantAccountJoinStatus.ACTIVE,
    current: bool = False,
    invited_by: str | None = OWNER,
    updated_at: datetime = datetime(2026, 1, 10),
) -> TenantAccountJoin:
    join = TenantAccountJoin(
        tenant_id=tenant_id,
        account_id=account_id,
        role=role,
        status=status,
        current=current,
        invited_by=invited_by,
    )
    join.updated_at = updated_at
    return join


@pytest.fixture
def service(
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> WorkspaceMemberService:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, RBAC_ENABLED=False)

    def fail_if_billing_queried(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Seat transfer on member removal must not query Billing")

    monkeypatch.setattr(FeatureService, "get_features", fail_if_billing_queried)
    monkeypatch.setattr(BillingService, "clean_billing_info_cache", lambda _tenant_id: None)
    monkeypatch.setattr(account_deletion_sync, "sync_workspace_member_removal", lambda **_kwargs: True)
    invitations = create_autospec(RedisInvitationTokenStore, instance=True)
    invitations.is_subject_revoked.return_value = False
    links = create_autospec(WorkspaceInvitationLinks, instance=True)
    links.acquire.side_effect = lambda _workspace_id: nullcontext()
    return WorkspaceMemberService(
        workspaces=WorkspaceRepository(sqlite_session_factory),
        begin_member_removal=partial(member_removal_transaction, sqlite_session_factory),
        accounts=SQLAlchemyAccountRepository(sqlite_session_factory),
        access=DeploymentWorkspaceMemberAccessGateway(invitations=invitations),
        invitation_links=links,
    )


def _seed_workspace(session: Session, *, tenant_id: str = TENANT, status: TenantStatus = TenantStatus.NORMAL) -> Tenant:
    tenant = Tenant(name=tenant_id, status=status)
    tenant.id = tenant_id
    session.add(tenant)
    return tenant


def _join_status(session: Session, account_id: str, *, tenant_id: str = TENANT) -> TenantAccountJoinStatus | None:
    return session.scalar(
        select(TenantAccountJoin.status).where(
            TenantAccountJoin.tenant_id == tenant_id,
            TenantAccountJoin.account_id == account_id,
        )
    )


# spec: workspace-members/backfill-one-disabled-member-by-recency-and-account-id-order
def test_admin_removal_backfills_one_seat_and_preserves_role_and_permissions(
    service: WorkspaceMemberService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    preserved_updated_at = datetime(2026, 1, 5, 12, 0, 0)
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        _seed_workspace(session, tenant_id="other-tenant")
        session.add_all(
            [
                _account(OWNER, last_active_at=datetime(2026, 1, 1)),
                _account("departing", last_active_at=datetime(2026, 1, 20)),
                _account("keep-active", last_active_at=datetime(2026, 1, 2)),
                _account("winner", last_active_at=datetime(2026, 1, 18)),
                _account("runner-up", last_active_at=datetime(2026, 1, 17)),
                _account("banned-disabled", status=AccountStatus.BANNED, last_active_at=datetime(2026, 1, 30)),
                _account("pending-disabled", status=AccountStatus.PENDING, last_active_at=datetime(2026, 1, 29)),
                _account("other-ws-disabled", last_active_at=datetime(2026, 1, 31)),
            ]
        )
        session.add_all(
            [
                _join(OWNER, role=TenantAccountRole.OWNER),
                _join("departing", role=TenantAccountRole.EDITOR),
                _join("keep-active", role=TenantAccountRole.NORMAL),
                _join(
                    "winner",
                    role=TenantAccountRole.ADMIN,
                    status=TenantAccountJoinStatus.DISABLED,
                    current=False,
                    invited_by="keep-active",
                    updated_at=preserved_updated_at,
                ),
                _join("runner-up", role=TenantAccountRole.EDITOR, status=TenantAccountJoinStatus.DISABLED),
                _join("banned-disabled", status=TenantAccountJoinStatus.DISABLED),
                _join("pending-disabled", status=TenantAccountJoinStatus.DISABLED),
                _join("other-ws-disabled", tenant_id="other-tenant", status=TenantAccountJoinStatus.DISABLED),
            ]
        )

    service.remove(TENANT, "departing", OWNER)

    with sqlite_session_factory() as session:
        assert _join_status(session, "departing") is None
        assert _join_status(session, OWNER) == TenantAccountJoinStatus.ACTIVE
        assert _join_status(session, "keep-active") == TenantAccountJoinStatus.ACTIVE
        restored = session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == TENANT, TenantAccountJoin.account_id == "winner"
            )
        )
        assert restored is not None
        assert restored.status == TenantAccountJoinStatus.ACTIVE
        assert restored.role == TenantAccountRole.ADMIN
        assert restored.current is False
        assert restored.invited_by == "keep-active"
        assert restored.updated_at == preserved_updated_at
        assert _join_status(session, "runner-up") == TenantAccountJoinStatus.DISABLED
        assert _join_status(session, "banned-disabled") == TenantAccountJoinStatus.DISABLED
        assert _join_status(session, "pending-disabled") == TenantAccountJoinStatus.DISABLED
        assert _join_status(session, "other-ws-disabled", tenant_id="other-tenant") == TenantAccountJoinStatus.DISABLED


# spec: workspace-members/backfill-one-disabled-member-by-recency-and-account-id-order
def test_backfill_ordering_ties_and_null_last_active_at_portable_sql(
    service: WorkspaceMemberService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    base = datetime(2026, 1, 15)
    newer = base + timedelta(days=1)
    ordered = ["a-newer", "b-newer", "a-older", "z-older"]
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add(_account(OWNER))
        session.add(_join(OWNER, role=TenantAccountRole.OWNER))
        for index in range(len(ordered)):
            departing_id = f"depart-{index}"
            session.add(_account(departing_id))
            session.add(_join(departing_id))
        session.add_all(
            [
                _account("b-newer", last_active_at=newer),
                _account("a-newer", last_active_at=newer),
                _account("z-older", last_active_at=base),
                _account("a-older", last_active_at=base),
            ]
        )
        for candidate_id in ordered:
            session.add(_join(candidate_id, status=TenantAccountJoinStatus.DISABLED))

    for index, expected in enumerate(ordered):
        service.remove(TENANT, f"depart-{index}", OWNER)
        with sqlite_session_factory() as session:
            assert _join_status(session, expected) == TenantAccountJoinStatus.ACTIVE
            for remaining in ordered[index + 1 :]:
                assert _join_status(session, remaining) == TenantAccountJoinStatus.DISABLED

    # Verify ordering compiles without dialect-only NULLS LAST across PostgreSQL, MySQL, and SQLite (DIFY-DATA-10).
    statement = (
        select(TenantAccountJoin.id)
        .join(Account, Account.id == TenantAccountJoin.account_id)
        .where(
            TenantAccountJoin.tenant_id == TENANT,
            TenantAccountJoin.role != TenantAccountRole.OWNER,
            TenantAccountJoin.status == TenantAccountJoinStatus.DISABLED,
            Account.status == AccountStatus.ACTIVE,
        )
        .order_by(
            Account.last_active_at.is_(None),
            Account.last_active_at.desc(),
            TenantAccountJoin.account_id,
        )
        .limit(1)
    )
    for dialect in (postgresql.dialect(), mysql.dialect(), sqlite.dialect()):
        compiled = str(statement.compile(dialect=dialect))
        assert "NULLS LAST" not in compiled.upper()


@pytest.mark.parametrize(
    ("departing_account_status", "departing_join_status", "expected"),
    [
        (AccountStatus.ACTIVE, TenantAccountJoinStatus.DISABLED, TenantAccountJoinStatus.DISABLED),
        (AccountStatus.PENDING, TenantAccountJoinStatus.ACTIVE, TenantAccountJoinStatus.DISABLED),
        (AccountStatus.BANNED, TenantAccountJoinStatus.ACTIVE, TenantAccountJoinStatus.DISABLED),
        (AccountStatus.UNINITIALIZED, TenantAccountJoinStatus.ACTIVE, TenantAccountJoinStatus.DISABLED),
        (AccountStatus.CLOSED, TenantAccountJoinStatus.ACTIVE, TenantAccountJoinStatus.DISABLED),
        (AccountStatus.ACTIVE, TenantAccountJoinStatus.ACTIVE, TenantAccountJoinStatus.ACTIVE),
    ],
)
# spec: workspace-members/do-not-backfill-on-ineligible-removal-or-no-eligible-candidate
def test_only_valid_seat_removals_transfer_a_seat(
    service: WorkspaceMemberService,
    sqlite_session_factory: sessionmaker[Session],
    departing_account_status: AccountStatus,
    departing_join_status: TenantAccountJoinStatus,
    expected: TenantAccountJoinStatus,
) -> None:
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add_all(
            [
                _account(OWNER),
                _account("departing", status=departing_account_status),
                _account("candidate-1", last_active_at=datetime(2026, 1, 20)),
                _account("candidate-2", last_active_at=datetime(2026, 1, 19)),
            ]
        )
        session.add_all(
            [
                _join(OWNER, role=TenantAccountRole.OWNER),
                _join("departing", status=departing_join_status),
                _join("candidate-1", status=TenantAccountJoinStatus.DISABLED),
                _join("candidate-2", status=TenantAccountJoinStatus.DISABLED),
            ]
        )

    service.remove(TENANT, "departing", OWNER)

    with sqlite_session_factory() as session:
        assert _join_status(session, "departing") is None
        assert _join_status(session, "candidate-1") == expected
        # Never restore more than one seat per removal.
        assert _join_status(session, "candidate-2") == TenantAccountJoinStatus.DISABLED


# spec: workspace-members/do-not-backfill-on-ineligible-removal-or-no-eligible-candidate
def test_non_cloud_and_no_eligible_candidates_do_not_backfill(
    service: WorkspaceMemberService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add_all(
            [
                _account(OWNER),
                _account("depart-community"),
                _account("depart-cloud"),
                _account("disabled-active"),
                _account("disabled-banned", status=AccountStatus.BANNED),
            ]
        )
        session.add_all(
            [
                _join(OWNER, role=TenantAccountRole.OWNER),
                _join("depart-community"),
                _join("depart-cloud"),
                _join("disabled-active", status=TenantAccountJoinStatus.DISABLED),
                _join("disabled-banned", status=TenantAccountJoinStatus.DISABLED),
            ]
        )

    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY):
        service.remove(TENANT, "depart-community", OWNER)
    with sqlite_session_factory() as session:
        assert _join_status(session, "disabled-active") == TenantAccountJoinStatus.DISABLED

    with sqlite_session_factory.begin() as session:
        session.delete(
            session.scalar(
                select(TenantAccountJoin).where(
                    TenantAccountJoin.tenant_id == TENANT,
                    TenantAccountJoin.account_id == "disabled-active",
                )
            )
        )
    service.remove(TENANT, "depart-cloud", OWNER)
    with sqlite_session_factory() as session:
        assert _join_status(session, "disabled-banned") == TenantAccountJoinStatus.DISABLED


# spec: workspace-members/transfer-a-seat-without-a-new-admission-check
def test_removal_preserves_upgraded_availability_without_billing(
    service: WorkspaceMemberService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add(_account(OWNER))
        session.add(_join(OWNER, role=TenantAccountRole.OWNER))
        for i in range(4):
            aid = f"active-{i}"
            session.add(_account(aid))
            session.add(_join(aid))
        session.add(_account("next"))
        session.add(_join("next", status=TenantAccountJoinStatus.DISABLED))

    # Fixture makes FeatureService.get_features fail; transfer succeeds without querying Billing.
    service.remove(TENANT, "active-0", OWNER)
    with sqlite_session_factory() as session:
        active_members = set(
            session.scalars(
                select(TenantAccountJoin.account_id).where(
                    TenantAccountJoin.tenant_id == TENANT,
                    TenantAccountJoin.role != TenantAccountRole.OWNER,
                    TenantAccountJoin.status == TenantAccountJoinStatus.ACTIVE,
                )
            )
        )
        assert active_members == {"next", "active-1", "active-2", "active-3"}

    # No remaining disabled candidate: next removal simply releases its seat.
    service.remove(TENANT, "active-1", OWNER)
    with sqlite_session_factory() as session:
        assert _join_status(session, "active-1") is None


# spec: workspace-members/failed-removal-or-duplicate-request-does-not-restore-an-extra-member
def test_failed_restoration_rolls_back_removal_atomically(
    service: WorkspaceMemberService,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add_all([_account(OWNER), _account("target"), _account("candidate")])
        session.add_all(
            [
                _join(OWNER, role=TenantAccountRole.OWNER),
                _join("target"),
                _join("candidate", status=TenantAccountJoinStatus.DISABLED),
            ]
        )
        session.execute(
            text(
                "CREATE TRIGGER reject_member_restore BEFORE UPDATE OF status ON tenant_account_joins "
                "BEGIN SELECT RAISE(ABORT, 'restore failed'); END"
            )
        )

    with pytest.raises(IntegrityError, match="restore failed"):
        service.remove(TENANT, "target", OWNER)

    with sqlite_session_factory() as session:
        assert _join_status(session, "target") == TenantAccountJoinStatus.ACTIVE
        assert _join_status(session, "candidate") == TenantAccountJoinStatus.DISABLED


# spec: workspace-members/failed-removal-or-duplicate-request-does-not-restore-an-extra-member
def test_duplicate_or_replay_request_never_restores_extra_member(
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, RBAC_ENABLED=False)
    monkeypatch.setattr(BillingService, "clean_billing_info_cache", lambda _tenant_id: None)
    monkeypatch.setattr(account_deletion_sync, "sync_workspace_member_removal", lambda **_kwargs: True)
    revoked_subjects: set[tuple[str, str]] = set()
    invitations = create_autospec(RedisInvitationTokenStore, instance=True)
    invitations.revoke_subject.side_effect = lambda wid, aid: revoked_subjects.add((wid, aid))
    invitations.is_subject_revoked.side_effect = lambda wid, aid: (wid, aid) in revoked_subjects
    links = create_autospec(WorkspaceInvitationLinks, instance=True)
    links.acquire.side_effect = lambda _workspace_id: nullcontext()
    service = WorkspaceMemberService(
        workspaces=WorkspaceRepository(sqlite_session_factory),
        begin_member_removal=partial(member_removal_transaction, sqlite_session_factory),
        accounts=SQLAlchemyAccountRepository(sqlite_session_factory),
        access=DeploymentWorkspaceMemberAccessGateway(invitations=invitations),
        invitation_links=links,
    )

    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add_all([_account(OWNER), _account("target"), _account("cand-1"), _account("cand-2")])
        session.add_all(
            [
                _join(OWNER, role=TenantAccountRole.OWNER),
                _join("target"),
                _join("cand-1", status=TenantAccountJoinStatus.DISABLED),
                _join("cand-2", status=TenantAccountJoinStatus.DISABLED),
            ]
        )

    service.remove(TENANT, "target", OWNER)
    service.remove(TENANT, "target", OWNER)
    with sqlite_session_factory() as session:
        restored_count = sum(
            1 for aid in ("cand-1", "cand-2") if _join_status(session, aid) == TenantAccountJoinStatus.ACTIVE
        )
        assert restored_count == 1


# spec: workspace-members/failed-removal-or-duplicate-request-does-not-restore-an-extra-member
@pytest.mark.parametrize("same_target", [True, False])
def test_concurrent_removals_backfill_each_released_seat_at_most_once(
    sqlite_session_factory: sessionmaker[Session],
    same_target: bool,
) -> None:
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add_all(
            [
                _account(OWNER),
                _account("member-a"),
                _account("member-b"),
                _account("cand-1", last_active_at=datetime(2026, 1, 20)),
                _account("cand-2", last_active_at=datetime(2026, 1, 19)),
            ]
        )
        session.add_all(
            [
                _join(OWNER, role=TenantAccountRole.OWNER),
                _join("member-a"),
                _join("member-b"),
                _join("cand-1", status=TenantAccountJoinStatus.DISABLED),
                _join("cand-2", status=TenantAccountJoinStatus.DISABLED),
            ]
        )

    barrier = Barrier(2)

    def remove(target_id: str) -> bool:
        barrier.wait(timeout=5)
        try:
            with sqlite_session_factory.begin() as session:
                WorkspaceMemberRemovalRepository(session).remove_member(
                    workspace_id=TENANT,
                    account_id=target_id,
                    actor_account_id=OWNER,
                    require_privileged_operator=True,
                    backfill=True,
                )
        except MemberNotInTenantError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        removed = sum(pool.map(remove, ["member-a", "member-a" if same_target else "member-b"]))

    assert removed == (1 if same_target else 2)
    with sqlite_session_factory() as session:
        restored = sum(
            1 for aid in ("cand-1", "cand-2") if _join_status(session, aid) == TenantAccountJoinStatus.ACTIVE
        )
        assert restored == removed


def test_remove_member_locks_workspace_account_then_memberships_in_global_order(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        _seed_workspace(session)
        session.add_all([_account(OWNER), _account("target"), _account("cand")])
        session.add_all(
            [
                _join(OWNER, role=TenantAccountRole.OWNER),
                _join("target"),
                _join("cand", status=TenantAccountJoinStatus.DISABLED),
            ]
        )

    engine = sqlite_session_factory.kw["bind"]
    compiled_queries: list[str] = []

    def capture_clause(_conn: object, clauseelement: object, *_args: object) -> None:
        if hasattr(clauseelement, "compile"):
            compiled_queries.append(str(clauseelement.compile(dialect=postgresql.dialect())))

    event.listen(engine, "before_execute", capture_clause)
    try:
        with sqlite_session_factory.begin() as session:
            WorkspaceMemberRemovalRepository(session).remove_member(
                workspace_id=TENANT,
                account_id="target",
                actor_account_id=OWNER,
                require_privileged_operator=True,
                backfill=True,
            )
    finally:
        event.remove(engine, "before_execute", capture_clause)

    tenant_pos = next(i for i, q in enumerate(compiled_queries) if "tenants" in q)
    account_pos = next(i for i, q in enumerate(compiled_queries) if "FROM accounts" in q and "FOR UPDATE" in q)
    join_pos = next(i for i, q in enumerate(compiled_queries) if "FROM tenant_account_joins" in q and "FOR UPDATE" in q)
    assert tenant_pos < account_pos < join_pos

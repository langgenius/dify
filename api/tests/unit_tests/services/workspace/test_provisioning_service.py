"""Internal provisioning policy and the existing tenant write path."""

from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext
from datetime import datetime
from threading import Barrier, Lock, Thread
from typing import cast
from unittest.mock import Mock, create_autospec
from uuid import uuid4

import pytest
from blinker import Signal
from sqlalchemy import Select, event, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Mapper, ORMExecuteState, Session, sessionmaker

from enums import DeploymentEdition
from enums.account import TenantAccountJoinStatus
from models.account import (
    Account,
    AccountStatus,
    Tenant,
    TenantAccountJoin,
    TenantAccountRole,
    TenantPluginAutoUpgradeStrategy,
    TenantStatus,
)
from repositories.account.repository import SQLAlchemyAccountRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.account_errors import AccountNotFoundError
from services.entities.account_entities import AccountSnapshot
from services.entities.feature_entities import LicenseModel
from services.errors.workspace import (
    ActiveWorkspaceAlreadyExistsError,
    InvalidWorkspaceMemberRoleError,
    WorkspaceIDConflictError,
    WorkSpaceNotAllowedCreateError,
    WorkspaceNotFoundError,
    WorkspaceOwnerNotFoundError,
    WorkspacesLimitExceededError,
)
from services.workspace import gateways
from services.workspace.contracts import CreatedWorkspace, WorkspaceCreation
from services.workspace.gateways import WorkspaceProvisioningEffectsGateway
from services.workspace.provisioning_service import (
    WorkspaceCreationPolicy,
    WorkspaceMembershipQuery,
    WorkspaceMemberWriter,
    WorkspaceOwnerQuery,
    WorkspaceProvisioningEffects,
    WorkspaceProvisioningService,
    WorkspaceProvisioningStore,
    WorkspaceQuotaGuard,
)
from tests.helpers.unit.account_domain import AccountDomain

OWNER = AccountSnapshot(
    "account",
    "Owner",
    "owner@example.com",
    None,
    False,
    "en-US",
    "light",
    "UTC",
    None,
    None,
    "active",
    datetime(2026, 1, 1),
    datetime(2026, 1, 1),
)


def test_owner_lookup_is_exact_and_tolerates_duplicate_emails(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory() as session:
        first = Account(name="First", email="owner@example.com")
        second = Account(name="Second", email="owner@example.com")
        session.add_all([first, second])
        session.commit()
        owner_ids = {first.id, second.id}
    repository = SQLAlchemyAccountRepository(sqlite_session_factory)
    gateway = create_autospec(WorkspaceProvisioningStore, instance=True)
    service = _service(owners=repository, provisioning=gateway)
    service.create(name="Test", owner_email="owner@example.com")
    assert gateway.provision.call_args.kwargs["owner_id"] in owner_ids
    with pytest.raises(WorkspaceOwnerNotFoundError):
        service.create(name="Test", owner_email="OWNER@example.com")
    assert gateway.provision.call_count == 1


@pytest.mark.parametrize("role", ["owner", "unknown", "ADMIN"])
def test_invalid_roles_are_rejected_before_writes(role: str) -> None:
    gateway = create_autospec(WorkspaceProvisioningStore, instance=True)
    service = _service(owners=create_autospec(WorkspaceOwnerQuery, instance=True), provisioning=gateway)
    with pytest.raises(InvalidWorkspaceMemberRoleError):
        service.join_member(
            workspace_id="w", account_id="a", email="a@example.com", role=role, operator_account_id=None
        )
    cast(Mock, service._members).join_member.assert_not_called()


def test_member_operator_is_forwarded() -> None:
    gateway = create_autospec(WorkspaceProvisioningStore, instance=True)
    service = _service(owners=create_autospec(WorkspaceOwnerQuery, instance=True), provisioning=gateway)
    service.join_member(
        workspace_id="w", account_id="a", email="a@example.com", role="editor", operator_account_id="operator"
    )
    cast(Mock, service._members).join_member.assert_called_once_with(
        workspace_id="w",
        account_id="a",
        email="a@example.com",
        role=TenantAccountRole.EDITOR,
        operator_account_id="operator",
    )


def test_missing_owner_is_rejected_before_creation() -> None:
    owners = create_autospec(WorkspaceOwnerQuery, instance=True)
    owners.find_first_by_email.return_value = None
    gateway = create_autospec(WorkspaceProvisioningStore, instance=True)
    service = _service(owners=owners, provisioning=gateway)
    with pytest.raises(WorkspaceOwnerNotFoundError):
        service.create(name="Test", owner_email="owner@example.com")
    gateway.provision.assert_not_called()


@pytest.mark.parametrize("owner_email", [None, "owner@example.com"])
def test_create_delegation(owner_email: str | None) -> None:
    owners = create_autospec(WorkspaceOwnerQuery, instance=True)
    owners.find_first_by_email.return_value = OWNER
    gateway = create_autospec(WorkspaceProvisioningStore, instance=True)
    policies = create_autospec(WorkspaceCreationPolicy, instance=True)
    policies.has_workspace_capacity.return_value = True
    quota_guard = create_autospec(WorkspaceQuotaGuard, instance=True)
    quota_guard.acquire.side_effect = lambda: nullcontext(lambda: None)
    result = CreatedWorkspace("w", "Test", "sandbox", "normal", None, None, None, {})
    gateway.provision.return_value = result
    service = _service(owners=owners, provisioning=gateway, policies=policies, quota_guard=quota_guard)
    assert service.create(name="Test", owner_email=owner_email) is result
    assert gateway.provision.call_args.kwargs["owner_id"] == (OWNER.id if owner_email else None)
    if owner_email is None:
        owners.find_first_by_email.assert_not_called()
        policies.has_workspace_capacity.assert_not_called()
        quota_guard.acquire.assert_not_called()


def test_workspace_quota_guard_serializes_different_owners_through_commit(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        owners = [Account(name=f"Owner {index}", email=f"owner-{index}@example.com") for index in range(2)]
        session.add_all(owners)
    owner_ids = tuple(owner.id for owner in owners)

    start = Barrier(2)
    capacity_prechecks = Barrier(2)
    capacity_call_lock = Lock()
    capacity_calls = 0
    observed_counts: list[int] = []
    phases: list[tuple[str, bool]] = []

    class DatabaseCapacityPolicy:
        def is_workspace_creation_allowed(self) -> bool:
            return True

        def has_workspace_capacity(self) -> bool:
            nonlocal capacity_calls
            with sqlite_session_factory() as session:
                count = session.scalar(select(func.count(Tenant.id))) or 0
            with capacity_call_lock:
                capacity_calls += 1
                call_number = capacity_calls
                observed_counts.append(count)
            # Force both transaction-external prechecks to observe the same
            # remaining slot before either request reaches the global guard.
            if call_number <= 2:
                capacity_prechecks.wait()
            return count < 1

    class ThreadQuotaGuard:
        def __init__(self) -> None:
            self._lock = Lock()
            self.active = False
            self.ownership_checks = 0

        @contextmanager
        def acquire(self) -> Generator[Callable[[], None]]:
            self._lock.acquire()
            assert not self.active
            self.active = True
            phases.append(("guard-enter", self.active))

            def assert_owned() -> None:
                self.ownership_checks += 1
                assert self.active

            try:
                yield assert_owned
            finally:
                phases.append(("guard-exit", self.active))
                self.active = False
                self._lock.release()

    repository = WorkspaceRepository(sqlite_session_factory)
    effects = create_autospec(WorkspaceProvisioningEffects, instance=True)
    effects.prepare.side_effect = lambda name: WorkspaceCreation(str(uuid4()), name, "key", 0, {})
    guard = ThreadQuotaGuard()
    service = WorkspaceProvisioningService(
        owners=SQLAlchemyAccountRepository(sqlite_session_factory),
        provisioning=repository,
        effects=effects,
        policies=DatabaseCapacityPolicy(),
        quota_guard=guard,
        memberships=repository,
        members=create_autospec(WorkspaceMemberWriter, instance=True),
    )
    effects.created.side_effect = lambda *_args, **_kwargs: phases.append(("created", guard.active))

    def committed(_session: Session) -> None:
        phases.append(("commit", guard.active))

    results: list[object] = []

    def create(account_id: str) -> None:
        start.wait()
        try:
            results.append(service.create_owner_workspace(account_id))
        except Exception as error:
            results.append(error)

    event.listen(sqlite_session_factory, "after_commit", committed)
    threads = [Thread(target=create, args=(account_id,)) for account_id in owner_ids]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
            assert not thread.is_alive()
    finally:
        event.remove(sqlite_session_factory, "after_commit", committed)

    assert len([result for result in results if isinstance(result, CreatedWorkspace)]) == 1
    assert len([result for result in results if isinstance(result, WorkspacesLimitExceededError)]) == 1
    assert observed_counts == [0, 0, 0, 1]
    assert guard.ownership_checks == 2
    assert ("commit", True) in phases
    assert ("created", False) in phases
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count(Tenant.id))) == 1
        assert session.scalar(select(func.count(TenantAccountJoin.id))) == 1


@pytest.fixture
def gateway(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
) -> tuple[WorkspaceProvisioningService, Signal]:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, RBAC_ENABLED=False)
    monkeypatch.setattr(gateways.SystemFeatureService, "is_workspace_creation_allowed", lambda: True)
    monkeypatch.setattr(gateways.SystemFeatureService, "get_license", lambda: LicenseModel())
    monkeypatch.setattr(gateways, "generate_key_pair", lambda _workspace_id: "public-key")
    signal = Signal()
    monkeypatch.setattr(gateways, "tenant_was_created", signal)
    return _service(
        owners=SQLAlchemyAccountRepository(sqlite_session_factory),
        provisioning=WorkspaceRepository(sqlite_session_factory),
        effects=WorkspaceProvisioningEffectsGateway(),
    ), signal


@pytest.mark.parametrize("with_owner", [False, True])
def test_creation_reuses_defaults_and_emits_one_event(
    gateway: tuple[WorkspaceProvisioningService, Signal],
    sqlite_session_factory: sessionmaker[Session],
    with_owner: bool,
) -> None:
    adapter, signal = gateway
    with sqlite_session_factory() as session:
        account = Account(name="Owner", email="owner@example.com")
        session.add(account)
        session.commit()
        account_id = account.id
    emitted = []

    def record(tenant: CreatedWorkspace) -> None:
        with sqlite_session_factory() as session:
            assert session.get(Tenant, tenant.id) is not None
        emitted.append(tenant.id)

    signal.connect(record)
    result = adapter.create(name="Created", owner_email="owner@example.com" if with_owner else None)
    assert result.name == "Created"
    assert result.encrypt_public_key == "public-key"
    assert emitted == [result.id]
    with sqlite_session_factory() as session:
        tenant = session.get(Tenant, result.id)
        assert tenant is not None
        assert tenant.name == "Created"
        strategies = session.scalars(
            select(TenantPluginAutoUpgradeStrategy).where(TenantPluginAutoUpgradeStrategy.tenant_id == result.id)
        ).all()
        assert len(strategies) == len(gateways.TenantPluginAutoUpgradeCategory)
        for strategy in strategies:
            assert strategy.strategy_setting == gateways.PluginAutoUpgradeService.default_strategy_setting_for_category(
                strategy.category
            )
            assert strategy.upgrade_time_of_day == gateways.PluginAutoUpgradeService.default_upgrade_time_of_day(
                result.id
            )
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.tenant_id == result.id))
        if with_owner:
            assert membership is not None
            assert membership.account_id == account_id
            assert membership.role == TenantAccountRole.OWNER
        else:
            assert membership is None


def test_missing_owner_cannot_create_or_emit(
    gateway: tuple[WorkspaceProvisioningService, Signal], sqlite_session_factory: sessionmaker[Session]
) -> None:
    adapter, signal = gateway
    emitted = []

    def record(tenant: CreatedWorkspace) -> None:
        emitted.append(tenant.id)

    signal.connect(record)
    with pytest.raises(WorkspaceOwnerNotFoundError):
        adapter.create(name="Absent", owner_email="missing@example.com")
    with sqlite_session_factory() as session:
        assert session.scalar(select(Tenant.id)) is None
    assert emitted == []


def test_membership_uses_explicit_session_and_preserves_current(
    account_domain: AccountDomain,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    adapter = account_domain.members
    with sqlite_session_factory() as session:
        account = Account(name="Member", email="member@example.com")
        tenant = Tenant(name="Target")
        session.add_all([account, tenant])
        session.commit()
        account_id, workspace_id = (account.id, tenant.id)
    for role in (TenantAccountRole.NORMAL, TenantAccountRole.EDITOR):
        result = adapter.join_member(
            workspace_id=workspace_id,
            account_id=account_id,
            email="member@example.com",
            role=role,
            operator_account_id=None,
        )
        assert result.role == role.value
    with sqlite_session_factory() as session:
        membership = session.scalar(select(TenantAccountJoin))
        assert membership is not None
        assert membership.role == TenantAccountRole.EDITOR
        assert not membership.current
    with pytest.raises(AccountNotFoundError):
        adapter.join_member(
            workspace_id=workspace_id,
            account_id=account_id,
            email="wrong@example.com",
            role=TenantAccountRole.NORMAL,
            operator_account_id=None,
        )
    with pytest.raises(WorkspaceNotFoundError):
        adapter.join_member(
            workspace_id="absent",
            account_id=account_id,
            email="member@example.com",
            role=TenantAccountRole.NORMAL,
            operator_account_id=None,
        )


def test_provisioning_rolls_back_the_entire_aggregate_when_defaults_fail(
    account_domain: AccountDomain, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    emitted: list[str] = []
    signal = Signal()
    monkeypatch.setattr(gateways, "tenant_was_created", signal)

    def record(tenant: CreatedWorkspace) -> None:
        emitted.append(tenant.id)

    def reject_strategy(
        _mapper: Mapper[TenantPluginAutoUpgradeStrategy],
        _connection: Connection,
        _strategy: TenantPluginAutoUpgradeStrategy,
    ) -> None:
        raise RuntimeError("Strategy write failed")

    signal.connect(record)
    event.listen(TenantPluginAutoUpgradeStrategy, "before_insert", reject_strategy)
    try:
        with pytest.raises(RuntimeError, match="Strategy write failed"):
            account_domain.provisioning.create_with_owner_workspace(
                email="new@example.com", name="New", interface_language="en-US", timezone="UTC", ip_address="127.0.0.1"
            )
    finally:
        event.remove(TenantPluginAutoUpgradeStrategy, "before_insert", reject_strategy)

    with sqlite_session_factory() as session:
        for model in (Account, Tenant, TenantAccountJoin, TenantPluginAutoUpgradeStrategy):
            assert session.scalar(select(model.id)) is None
    assert emitted == []


# spec: workspace-lifecycle / EE - Owned workspace creation uses the internal caller's assigned ID
def test_provisioning_reserves_requested_workspace_id_before_preparation(
    account_domain: AccountDomain, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = account_domain.accounts.create_account("owner@example.com", "Owner", "en-US")
    other_owner = account_domain.accounts.create_account("other@example.com", "Other", "en-US")
    workspace_id = str(uuid4())
    effects = create_autospec(WorkspaceProvisioningEffects, instance=True)
    effects.prepare.return_value = WorkspaceCreation(workspace_id, "Lab", "workspace-public-key", 0, {})
    monkeypatch.setattr(account_domain.provisioning, "_effects", effects)

    created = account_domain.provisioning.create(name="Lab", owner_email=owner.email, workspace_id=workspace_id)
    assert created.id == workspace_id
    with pytest.raises(WorkspaceIDConflictError):
        account_domain.provisioning.create(name="Other Lab", owner_email=other_owner.email, workspace_id=workspace_id)

    effects.prepare.assert_called_once_with("Lab", workspace_id=workspace_id)
    effects.bind_owner.assert_called_once_with(workspace_id, owner.id)
    with sqlite_session_factory() as session:
        tenant = session.get(Tenant, workspace_id)
        assert tenant is not None
        assert tenant.name == "Lab"
        assert tenant.encrypt_public_key == "workspace-public-key"
        assert session.scalars(select(TenantAccountJoin.account_id)).all() == [owner.id]


def test_initial_workspace_creation_is_idempotent(
    account_domain: AccountDomain, sqlite_session_factory: sessionmaker[Session]
) -> None:
    account = account_domain.accounts.create_account("owner@example.com", "Owner", "en-US")
    account_domain.provisioning.ensure_owner_workspace(account.id)
    account_domain.provisioning.ensure_owner_workspace(account.id)

    with sqlite_session_factory() as session:
        assert len(session.scalars(select(Tenant.id)).all()) == 1


def test_competing_initial_workspace_skips_key_and_owner_binding(
    account_domain: AccountDomain, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    account = account_domain.accounts.create_account("owner@example.com", "Owner", "en-US")
    effects = create_autospec(WorkspaceProvisioningEffects, instance=True)
    effects.prepare.side_effect = [
        WorkspaceCreation("winner", "Owner's Workspace", "winner-key", 0, {}),
        WorkspaceCreation("skipped", "Owner's Workspace", "orphan-key", 0, {}),
    ]
    monkeypatch.setattr(account_domain.provisioning, "_effects", effects)
    competing_repository = WorkspaceRepository(sqlite_session_factory)
    competing_service = WorkspaceProvisioningService(
        owners=account_domain.repository,
        provisioning=competing_repository,
        effects=effects,
        policies=account_domain.policy,
        quota_guard=account_domain.provisioning._quota_guard,
        memberships=competing_repository,
        members=account_domain.members,
    )
    has_active_workspace = account_domain.workspaces.has_active_for_account

    def finish_competing_request_after_precheck(account_id: str) -> bool:
        # The winner commits after the losing request's first precheck. The
        # quota-guarded recheck must then skip before capacity or preparation.
        observed = has_active_workspace(account_id)
        if not observed:
            competing_service.ensure_owner_workspace(account_id)
        return observed

    monkeypatch.setattr(account_domain.workspaces, "has_active_for_account", finish_competing_request_after_precheck)
    account_domain.provisioning.ensure_owner_workspace(account.id)

    effects.prepare.assert_called_once_with("Owner's Workspace")
    effects.bind_owner.assert_called_once_with("winner", account.id)
    effects.created.assert_called_once()
    assert account_domain.policy.has_workspace_capacity.call_count == 1
    with sqlite_session_factory() as session:
        assert list(session.scalars(select(Tenant.id))) == ["winner"]
        assert list(session.scalars(select(TenantAccountJoin.tenant_id))) == ["winner"]


def test_initial_workspace_locks_before_preparation_and_publishes_after_commit(
    account_domain: AccountDomain, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    account = account_domain.accounts.create_account("owner@example.com", "Owner", "en-US")
    phases: list[str] = []
    effects = create_autospec(WorkspaceProvisioningEffects, instance=True)

    def record_lock(execution: ORMExecuteState) -> None:
        # SQLite exercises persistence; compile the actual ORM statement for
        # PostgreSQL to verify the row-lock clause that SQLite cannot execute.
        statement = execution.statement
        if isinstance(statement, Select) and "FOR UPDATE" in str(statement.compile(dialect=postgresql.dialect())):
            phases.append("lock")

    def prepare(_name: str) -> WorkspaceCreation:
        phases.append("prepare")
        return WorkspaceCreation("workspace", "Owner's Workspace", "key", 0, {})

    def bind_owner(_workspace_id: str, _account_id: str) -> None:
        phases.append("bind")

    def committed(_session: Session) -> None:
        phases.append("commit")

    def published(_workspace: CreatedWorkspace, *, owner_id: str | None) -> None:
        assert owner_id == account.id
        phases.append("publish")

    effects.prepare.side_effect = prepare
    effects.bind_owner.side_effect = bind_owner
    effects.created.side_effect = published
    monkeypatch.setattr(account_domain.provisioning, "_effects", effects)
    event.listen(sqlite_session_factory, "do_orm_execute", record_lock)
    event.listen(sqlite_session_factory, "after_commit", committed)
    try:
        account_domain.provisioning.ensure_owner_workspace(account.id)
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", record_lock)
        event.remove(sqlite_session_factory, "after_commit", committed)

    assert phases == ["lock", "prepare", "bind", "commit", "publish"]


def _service(
    *,
    owners: WorkspaceOwnerQuery,
    provisioning: WorkspaceProvisioningStore,
    effects: WorkspaceProvisioningEffects | None = None,
    policies: WorkspaceCreationPolicy | None = None,
    quota_guard: WorkspaceQuotaGuard | None = None,
) -> WorkspaceProvisioningService:
    """Use the supplied effects, or prepare autospecced effects when omitted or None."""
    if policies is None:
        policy_mock = create_autospec(WorkspaceCreationPolicy, instance=True)
        policy_mock.has_workspace_capacity.return_value = True
        policy: WorkspaceCreationPolicy = policy_mock
    else:
        policy = policies
    if quota_guard is None:
        quota_guard_mock = create_autospec(WorkspaceQuotaGuard, instance=True)
        quota_guard_mock.acquire.side_effect = lambda: nullcontext(lambda: None)
        guard: WorkspaceQuotaGuard = quota_guard_mock
    else:
        guard = quota_guard
    if effects is None:
        prepared = create_autospec(WorkspaceProvisioningEffects, instance=True)
        prepared.prepare.return_value = WorkspaceCreation("w", "Test", "key", 0, {})
        effects = cast(WorkspaceProvisioningEffects, prepared)
    return WorkspaceProvisioningService(
        effects=effects,
        owners=owners,
        provisioning=provisioning,
        policies=policy,
        quota_guard=guard,
        memberships=create_autospec(WorkspaceMembershipQuery, instance=True),
        members=create_autospec(WorkspaceMemberWriter, instance=True),
    )


def test_activation_starts_at_workspace_commit_and_retries_reuse_membership(
    gateway: tuple[WorkspaceProvisioningService, Signal], sqlite_session_factory: sessionmaker[Session]
) -> None:
    service, signal = gateway
    with sqlite_session_factory.begin() as session:
        account = Account(name="End User", email="consumer@example.com", status=AccountStatus.UNINITIALIZED)
        account.created_at = datetime(2020, 1, 1)
        session.add(account)
        account_id = account.id
    emitted = []

    def observe(workspace: CreatedWorkspace) -> None:
        with sqlite_session_factory() as session:
            owner = session.get(Account, account_id)
            assert owner is not None
            assert owner.first_workspace_created_at == workspace.created_at
            assert owner.initialized_at == workspace.created_at
            assert owner.status == AccountStatus.ACTIVE
        emitted.append(workspace.id)

    signal.connect(observe)
    result = service.activate(account_id, name="First workspace")
    creation_allowed = service._policies.is_workspace_creation_allowed
    assert isinstance(creation_allowed, Mock)
    creation_allowed.return_value = False
    repeated = service.activate(account_id, name="Ignored retry name")

    assert result == repeated
    assert result.workspace_id is not None
    assert result.first_workspace_created_at is not None
    assert result.first_workspace_created_at > datetime(2020, 1, 1)
    assert emitted == [result.workspace_id]
    with sqlite_session_factory() as session:
        owner = session.get(Account, account_id)
        assert owner is not None
        assert owner.initialized_at == owner.first_workspace_created_at
        assert owner.status == AccountStatus.ACTIVE
        assert session.scalars(select(Tenant.id)).all() == [result.workspace_id]


@pytest.mark.parametrize("status", [AccountStatus.PENDING, AccountStatus.BANNED, AccountStatus.CLOSED])
def test_activation_keeps_non_uninitialized_account_lifecycles(
    gateway: tuple[WorkspaceProvisioningService, Signal],
    sqlite_session_factory: sessionmaker[Session],
    status: AccountStatus,
) -> None:
    service, _ = gateway
    with sqlite_session_factory.begin() as session:
        account = Account(name="Existing", email="existing@example.com", status=status)
        session.add(account)
        account_id = account.id

    result = service.activate(account_id, name="First workspace")

    assert result.workspace_id is not None
    with sqlite_session_factory() as session:
        owner = session.get(Account, account_id)
        assert owner is not None
        assert owner.status == status
        assert owner.initialized_at is None


def test_invited_membership_does_not_create_a_personal_workspace_or_start_activation(
    gateway: tuple[WorkspaceProvisioningService, Signal], sqlite_session_factory: sessionmaker[Session]
) -> None:
    service, _ = gateway
    with sqlite_session_factory.begin() as session:
        account = Account(name="Invited", email="invited@example.com")
        workspace = Tenant(name="Team")
        session.add_all([account, workspace])
        session.add(TenantAccountJoin(account_id=account.id, tenant_id=workspace.id, role=TenantAccountRole.NORMAL))
        account_id, workspace_id = account.id, workspace.id

    result = service.activate(account_id, name="Ignored")

    assert result.workspace_id == workspace_id
    assert result.first_workspace_created_at is None
    with sqlite_session_factory() as session:
        assert session.scalars(select(Tenant.id)).all() == [workspace_id]


def test_removed_workspace_does_not_reset_builder_origin(
    gateway: tuple[WorkspaceProvisioningService, Signal], sqlite_session_factory: sessionmaker[Session]
) -> None:
    service, _ = gateway
    first_created_at = datetime(2020, 1, 1)
    with sqlite_session_factory.begin() as session:
        account = Account(name="Builder", email="builder@example.com", first_workspace_created_at=first_created_at)
        session.add(account)
        account_id = account.id

    result = service.activate(account_id, name="Restored")

    assert result.workspace_id is not None
    assert result.first_workspace_created_at == first_created_at


@pytest.mark.parametrize("status", [TenantStatus.NORMAL, TenantStatus.ARCHIVE])
def test_activation_preserves_recorded_origin_with_existing_workspace(
    gateway: tuple[WorkspaceProvisioningService, Signal],
    sqlite_session_factory: sessionmaker[Session],
    status: TenantStatus,
) -> None:
    service, _ = gateway
    recorded_at = datetime(2019, 1, 1)
    historical_created_at = datetime(2020, 1, 1)
    with sqlite_session_factory.begin() as session:
        account = Account(name="Builder", email="builder@example.com", first_workspace_created_at=recorded_at)
        historical = Tenant(name="Historical", status=status)
        historical.created_at = historical_created_at
        session.add_all([account, historical])
        session.add(TenantAccountJoin(account_id=account.id, tenant_id=historical.id, role=TenantAccountRole.OWNER))
        account_id, historical_id = account.id, historical.id

    result = service.activate(account_id, name="Restored")
    repeated = service.activate(account_id, name="Repeated")

    assert result == repeated
    assert result.first_workspace_created_at == recorded_at
    assert (result.workspace_id == historical_id) is (status == TenantStatus.NORMAL)
    with sqlite_session_factory() as session:
        persisted = session.get(Account, account_id)
        assert persisted is not None
        assert persisted.first_workspace_created_at == recorded_at
        assert persisted.initialized_at is None


def test_activation_policy_failure_rolls_back_without_starting_builder_lifecycle(
    gateway: tuple[WorkspaceProvisioningService, Signal], sqlite_session_factory: sessionmaker[Session]
) -> None:
    service, _ = gateway
    with sqlite_session_factory.begin() as session:
        account = Account(name="User", email="user@example.com")
        session.add(account)
        account_id = account.id
    creation_allowed = service._policies.is_workspace_creation_allowed
    assert isinstance(creation_allowed, Mock)
    creation_allowed.return_value = False

    with pytest.raises(WorkSpaceNotAllowedCreateError):
        service.activate(account_id, name="Blocked")

    with sqlite_session_factory() as session:
        owner = session.get(Account, account_id)
        assert owner is not None
        assert owner.first_workspace_created_at is None
        assert session.scalar(select(Tenant.id)) is None


def test_activation_prepare_failure_rolls_back_membership_and_first_creation_time(
    gateway: tuple[WorkspaceProvisioningService, Signal],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = gateway
    with sqlite_session_factory.begin() as session:
        account = Account(name="User", email="user@example.com")
        session.add(account)
        account_id = account.id

    def fail_binding(workspace_id: str, account_id: str) -> None:
        assert workspace_id
        assert account_id
        raise RuntimeError("Binding unavailable")

    monkeypatch.setattr(service._effects, "bind_owner", fail_binding)
    with pytest.raises(RuntimeError, match="Binding unavailable"):
        service.activate(account_id, name="Interrupted")

    with sqlite_session_factory() as session:
        owner = session.get(Account, account_id)
        assert owner is not None
        assert owner.first_workspace_created_at is None
        assert session.scalar(select(Tenant.id)) is None
        assert session.scalar(select(TenantAccountJoin.id)) is None


# spec: workspace-lifecycle/self-service-sandbox-creation-is-rejected-when-an-active-workspace-exists-or-races
def test_self_create_sandbox_locks_rechecks_and_rejects_concurrent_duplicate(
    account_domain: AccountDomain,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = account_domain.accounts.create_account("member@example.com", "Member", "en-US")
    with sqlite_session_factory.begin() as session:
        disabled_ws = Tenant(name="Restricted Team")
        session.add(disabled_ws)
        session.flush()
        session.add(
            TenantAccountJoin(
                tenant_id=disabled_ws.id,
                account_id=account.id,
                role=TenantAccountRole.NORMAL,
                current=True,
                status=TenantAccountJoinStatus.DISABLED,
            )
        )
        disabled_ws_id = disabled_ws.id

    phases: list[str] = []
    effects = create_autospec(WorkspaceProvisioningEffects, instance=True)

    def record_lock(execution: ORMExecuteState) -> None:
        statement = execution.statement
        if isinstance(statement, Select) and "FOR UPDATE" in str(statement.compile(dialect=postgresql.dialect())):
            phases.append("lock")

    def prepare(name: str) -> WorkspaceCreation:
        phases.append("prepare")
        return WorkspaceCreation(f"ws-{len(phases)}", name, "key", 0, {})

    def bind_owner(_workspace_id: str, _account_id: str) -> None:
        phases.append("bind")

    def committed(_session: Session) -> None:
        phases.append("commit")

    def published(_workspace: CreatedWorkspace, *, owner_id: str | None) -> None:
        assert owner_id == second_account.id
        phases.append("publish")

    effects.prepare.side_effect = prepare
    effects.bind_owner.side_effect = bind_owner
    effects.created.side_effect = published
    monkeypatch.setattr(account_domain.provisioning, "_effects", effects)

    # Simulate a competing request committing a Sandbox right before the loser acquires the owner lock.
    original_provision = account_domain.workspaces.provision
    raced = False

    def race_before_loser_locks(
        prepare_cb: Callable[[], WorkspaceCreation],
        *,
        owner_id: str | None,
        account: object = None,
        only_if_no_active_workspace: bool = False,
        only_if_no_usable_workspace: bool = False,
        set_as_current: bool = False,
        before_commit: Callable[[], None],
        first_workspace_after_joining: str | None = None,
        requested_workspace: tuple[str, str] | None = None,
    ) -> CreatedWorkspace | None:
        nonlocal raced
        if not raced:
            raced = True
            winner = original_provision(
                lambda: WorkspaceCreation("winner-ws", "Winner Sandbox", "winner-key", 0, {}),
                owner_id=owner_id,
                only_if_no_usable_workspace=True,
                set_as_current=True,
                before_commit=lambda: None,
            )
            assert winner is not None
        assert account is None
        return original_provision(
            prepare_cb,
            owner_id=owner_id,
            only_if_no_active_workspace=only_if_no_active_workspace,
            only_if_no_usable_workspace=only_if_no_usable_workspace,
            set_as_current=set_as_current,
            before_commit=before_commit,
            first_workspace_after_joining=first_workspace_after_joining,
            requested_workspace=requested_workspace,
        )

    monkeypatch.setattr(account_domain.workspaces, "provision", race_before_loser_locks)
    with pytest.raises(ActiveWorkspaceAlreadyExistsError):
        account_domain.provisioning.create_sandbox_if_no_usable_workspace(account.id, name="Loser Sandbox")

    effects.prepare.assert_not_called()
    effects.bind_owner.assert_not_called()
    effects.created.assert_not_called()
    with sqlite_session_factory() as session:
        joins = {
            row.tenant_id: row
            for row in session.scalars(select(TenantAccountJoin).where(TenantAccountJoin.account_id == account.id))
        }
        assert set(joins) == {disabled_ws_id, "winner-ws"}
        assert joins[disabled_ws_id].current is False
        assert joins["winner-ws"].current is True
        assert joins["winner-ws"].role == TenantAccountRole.OWNER
        assert joins["winner-ws"].status == TenantAccountJoinStatus.ACTIVE

    # Clean eligible account verifies exact lock -> prepare -> bind -> commit -> publish order.
    monkeypatch.setattr(account_domain.workspaces, "provision", original_provision)
    second_account = account_domain.accounts.create_account("member2@example.com", "Member 2", "en-US")
    event.listen(sqlite_session_factory, "do_orm_execute", record_lock)
    event.listen(sqlite_session_factory, "after_commit", committed)
    try:
        created = account_domain.provisioning.create_sandbox_if_no_usable_workspace(second_account.id, name="Fresh")
    finally:
        event.remove(sqlite_session_factory, "do_orm_execute", record_lock)
        event.remove(sqlite_session_factory, "after_commit", committed)

    assert created.name == "Fresh"
    assert phases == ["lock", "prepare", "bind", "commit", "publish"]


def test_self_create_sandbox_enforces_creation_policy_and_capacity(
    account_domain: AccountDomain,
) -> None:
    account = account_domain.accounts.create_account("member@example.com", "Member", "en-US")
    account_domain.policy.is_workspace_creation_allowed.return_value = False
    with pytest.raises(WorkSpaceNotAllowedCreateError):
        account_domain.provisioning.create_sandbox_if_no_usable_workspace(account.id, name="Blocked")

    account_domain.policy.is_workspace_creation_allowed.return_value = True
    account_domain.policy.has_workspace_capacity.return_value = False
    with pytest.raises(WorkspacesLimitExceededError):
        account_domain.provisioning.create_sandbox_if_no_usable_workspace(account.id, name="Over Capacity")

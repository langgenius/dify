"""Unit tests for per-app Service API log-deletion settings service, adapter, and repository."""

from __future__ import annotations

from dataclasses import dataclass, field
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import LogDeletionKind
from enums import CloudPlan
from extensions.ext_redis import RedisClientWrapper
from machinery.context import RequestContext
from models import (
    Agent,
    AgentScope,
    AgentSource,
    App,
    AppMode,
    Tenant,
    TenantAccountJoin,
    TenantAccountRole,
    TenantStatus,
)
from repositories.log_deletion import SQLAlchemyAppApiLogDeletionSettingsRepository
from services.errors.billing import BillingError
from services.log_deletion import (
    AppApiLogDeletionSettings,
    AppApiLogDeletionSettingsService,
    AppLogDeletionTarget,
    LogDeletionApiDisabledAppError,
    LogDeletionAppNotFoundError,
    LogDeletionEntitlementUnavailableError,
    LogDeletionForbiddenError,
    LogDeletionPaidPlanRequiredAppError,
    LogDeletionUnsupportedAppModeAppError,
)
from services.log_deletion.settings_adapters import CloudLogDeletionEntitlementAdapter
from tests.helpers.unit.redis_commands import RedisCommandEmulator

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_OTHER_TENANT_ID = "99999999-9999-9999-9999-999999999999"
_APP_ID = "22222222-2222-2222-2222-222222222222"
_ACCOUNT_ID = "33333333-3333-3333-3333-333333333333"


def _context(tenant_id: str = _TENANT_ID, account_id: str = _ACCOUNT_ID) -> RequestContext:
    return RequestContext(
        account_id=account_id,
        active_workspace_id=tenant_id,
        request_id="req-1",
        trace_id="trace-1",
    )


@dataclass
class _FakeSettingsStore:
    target: AppLogDeletionTarget | None
    updates: list[tuple[str, str, bool, str]] = field(default_factory=list)

    def get_target(self, *, tenant_id: str, app_id: str) -> AppLogDeletionTarget | None:
        if self.target is None or self.target.tenant_id != tenant_id or self.target.app_id != app_id:
            return None
        return self.target

    def set_enabled(
        self,
        *,
        tenant_id: str,
        app_id: str,
        enabled: bool,
        updated_by: str,
    ) -> AppApiLogDeletionSettings | None:
        if self.target is None or self.target.tenant_id != tenant_id or self.target.app_id != app_id:
            return None
        self.updates.append((tenant_id, app_id, enabled, updated_by))
        self.target = AppLogDeletionTarget(
            tenant_id=self.target.tenant_id,
            app_id=self.target.app_id,
            mode=self.target.mode,
            enable_api_log_deletion=enabled,
        )
        return AppApiLogDeletionSettings(app_id=app_id, enable_api_log_deletion=enabled)


@dataclass
class _FakeMemberRoles:
    role: str | None

    def get_role(self, *, tenant_id: str, account_id: str) -> str | None:
        del tenant_id, account_id
        return self.role


@dataclass
class _FakeEntitlement:
    requires_paid: bool
    has_paid: bool
    checked_tenants: list[str] = field(default_factory=list)

    def requires_paid_plan(self) -> bool:
        return self.requires_paid

    def has_paid_plan(self, *, tenant_id: str) -> bool:
        self.checked_tenants.append(tenant_id)
        return self.has_paid


def _build_service(
    *,
    role: str | None = "owner",
    target: AppLogDeletionTarget | None = None,
    requires_paid: bool = True,
    has_paid: bool = True,
) -> tuple[AppApiLogDeletionSettingsService, _FakeSettingsStore, _FakeEntitlement]:
    store = _FakeSettingsStore(target=target)
    member_roles = _FakeMemberRoles(role=role)
    entitlement = _FakeEntitlement(requires_paid=requires_paid, has_paid=has_paid)
    service = AppApiLogDeletionSettingsService(store=store, member_roles=member_roles, entitlement=entitlement)
    return service, store, entitlement


def test_get_settings_returns_committed_toggle_for_owner() -> None:
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow", enable_api_log_deletion=False)
    service, _, _ = _build_service(role="owner", target=target)

    result = service.get_settings(_context(), _APP_ID)

    assert result == AppApiLogDeletionSettings(app_id=_APP_ID, enable_api_log_deletion=False)


def test_set_enabled_enforces_cloud_paid_plan_only_when_enabling() -> None:
    target = AppLogDeletionTarget(
        tenant_id=_TENANT_ID, app_id=_APP_ID, mode="advanced-chat", enable_api_log_deletion=True
    )

    # Free Cloud workspace cannot enable.
    free_service, free_store, free_entitlement = _build_service(
        role="owner", target=target, requires_paid=True, has_paid=False
    )
    with pytest.raises(LogDeletionPaidPlanRequiredAppError):
        free_service.set_enabled(_context(), _APP_ID, enabled=True)
    assert free_store.updates == []
    assert free_entitlement.checked_tenants == [_TENANT_ID]

    # Downgraded Cloud workspace CAN disable without hitting billing.
    disable_service, disable_store, disable_entitlement = _build_service(
        role="owner", target=target, requires_paid=True, has_paid=False
    )
    disabled = disable_service.set_enabled(_context(), _APP_ID, enabled=False)
    assert disabled == AppApiLogDeletionSettings(app_id=_APP_ID, enable_api_log_deletion=False)
    assert disable_entitlement.checked_tenants == []
    assert disable_store.updates == [(_TENANT_ID, _APP_ID, False, _ACCOUNT_ID)]


def test_set_enabled_allows_self_hosted_without_paid_plan() -> None:
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="agent", enable_api_log_deletion=False)
    service, store, entitlement = _build_service(role="owner", target=target, requires_paid=False, has_paid=False)

    updated = service.set_enabled(_context(), _APP_ID, enabled=True)

    assert updated == AppApiLogDeletionSettings(app_id=_APP_ID, enable_api_log_deletion=True)
    assert entitlement.checked_tenants == []
    assert store.updates == [(_TENANT_ID, _APP_ID, True, _ACCOUNT_ID)]


@pytest.mark.parametrize("role", ["admin", "editor"])
def test_non_owner_cannot_view_or_change_the_toggle(role: str) -> None:
    """Deny non-owners access before consulting billing or persisting any changes."""
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow", enable_api_log_deletion=True)
    service, store, entitlement = _build_service(role=role, target=target)
    with pytest.raises(LogDeletionForbiddenError):
        service.get_settings(_context(), _APP_ID)
    with pytest.raises(LogDeletionForbiddenError):
        service.set_enabled(_context(), _APP_ID, enabled=True)
    with pytest.raises(LogDeletionForbiddenError):
        service.set_enabled(_context(), _APP_ID, enabled=False)
    assert store.updates == []
    assert entitlement.checked_tenants == []


def test_service_rejects_missing_app_and_unsupported_mode() -> None:
    """Reject missing or unsupported targets even when the caller owns the workspace."""
    missing, _, _ = _build_service(role="owner", target=None)
    with pytest.raises(LogDeletionAppNotFoundError):
        missing.get_settings(_context(), _APP_ID)
    with pytest.raises(LogDeletionAppNotFoundError):
        missing.set_enabled(_context(), _APP_ID, enabled=True)

    unsupported_target = AppLogDeletionTarget(
        tenant_id=_TENANT_ID, app_id=_APP_ID, mode="rag-pipeline", enable_api_log_deletion=False
    )
    unsupported, _, _ = _build_service(role="owner", target=unsupported_target)
    with pytest.raises(LogDeletionUnsupportedAppModeAppError):
        unsupported.get_settings(_context(), _APP_ID)
    with pytest.raises(LogDeletionUnsupportedAppModeAppError):
        unsupported.set_enabled(_context(), _APP_ID, enabled=True)


def test_cloud_entitlement_adapter_fails_closed_on_billing_error(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = CloudLogDeletionEntitlementAdapter()

    monkeypatch.setattr(
        "services.log_deletion.settings_adapters.FeatureService.get_workspace_plan",
        lambda _t: CloudPlan.PROFESSIONAL,
    )
    assert adapter.has_paid_plan(tenant_id=_TENANT_ID) is True

    monkeypatch.setattr(
        "services.log_deletion.settings_adapters.FeatureService.get_workspace_plan",
        lambda _t: CloudPlan.SANDBOX,
    )
    assert adapter.has_paid_plan(tenant_id=_TENANT_ID) is False

    def _raise(_tenant_id: str) -> CloudPlan | None:
        raise BillingError("upstream timeout")

    monkeypatch.setattr("services.log_deletion.settings_adapters.FeatureService.get_workspace_plan", _raise)
    with pytest.raises(LogDeletionEntitlementUnavailableError):
        adapter.has_paid_plan(tenant_id=_TENANT_ID)


def test_sqlalchemy_settings_repository_enforces_workspace_and_hidden_agent_scope(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, MagicMock],
) -> None:
    """Only visible apps receive grants. Loss of a Redis key disables the grant without updating SQL."""
    tenant = Tenant(name="Active Workspace")
    tenant.id = _TENANT_ID
    archived_tenant = Tenant(name="Archived Workspace", status=TenantStatus.ARCHIVE)
    archived_tenant.id = _OTHER_TENANT_ID
    join_active = TenantAccountJoin(tenant_id=_TENANT_ID, account_id=_ACCOUNT_ID, role=TenantAccountRole.OWNER)
    join_archived = TenantAccountJoin(tenant_id=_OTHER_TENANT_ID, account_id=_ACCOUNT_ID, role=TenantAccountRole.OWNER)

    visible_app = App(
        tenant_id=_TENANT_ID, name="Chatflow", mode=AppMode.ADVANCED_CHAT, enable_site=False, enable_api=True
    )
    visible_app.id = _APP_ID
    hidden_app_id = "55555555-5555-5555-5555-555555555555"
    hidden_app = App(
        tenant_id=_TENANT_ID, name="Workflow Agent", mode=AppMode.AGENT, enable_site=False, enable_api=True
    )
    hidden_app.id = hidden_app_id
    hidden_agent = Agent(
        tenant_id=_TENANT_ID,
        backing_app_id=hidden_app_id,
        name="Workflow-only Agent",
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        created_by=_ACCOUNT_ID,
    )

    with sqlite_session_factory.begin() as session:
        session.add_all([tenant, archived_tenant, join_active, join_archived, visible_app, hidden_app, hidden_agent])

    redis, commands = redis_transport
    cache = RedisCommandEmulator()
    commands.side_effect = cache
    repo = SQLAlchemyAppApiLogDeletionSettingsRepository(session_factory=sqlite_session_factory, redis=redis)

    assert repo.get_role(tenant_id=_TENANT_ID, account_id=_ACCOUNT_ID) == "owner"
    assert repo.get_role(tenant_id=_OTHER_TENANT_ID, account_id=_ACCOUNT_ID) is None
    assert repo.get_target(tenant_id=_OTHER_TENANT_ID, app_id=_APP_ID) is None
    assert repo.get_target(tenant_id=_TENANT_ID, app_id=hidden_app_id) is None

    target = repo.get_target(tenant_id=_TENANT_ID, app_id=_APP_ID)
    assert target == AppLogDeletionTarget(
        tenant_id=_TENANT_ID, app_id=_APP_ID, mode="advanced-chat", enable_api_log_deletion=False
    )

    updated = repo.set_enabled(tenant_id=_TENANT_ID, app_id=_APP_ID, enabled=True, updated_by=_ACCOUNT_ID)
    assert updated == AppApiLogDeletionSettings(app_id=_APP_ID, enable_api_log_deletion=True)
    enabled = repo.get_target(tenant_id=_TENANT_ID, app_id=_APP_ID)
    assert enabled is not None
    assert enabled.enable_api_log_deletion
    cache.values.clear()  # Simulate expiry.
    assert repo.get_target(tenant_id=_TENANT_ID, app_id=_APP_ID) == target

    with sqlite_session_factory() as session:
        reloaded = session.get(App, _APP_ID)
        assert reloaded is not None
        assert reloaded.updated_by is None


def test_authorize_service_api_access_enforces_mode_toggle_and_cloud_entitlement() -> None:
    # Missing app -> not found.
    missing_svc, _, _ = _build_service(target=None)
    with pytest.raises(LogDeletionAppNotFoundError):
        missing_svc.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.WORKFLOW
        )

    # Mode mismatch -> unsupported app mode.
    wf_enabled = AppLogDeletionTarget(
        tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow", enable_api_log_deletion=True
    )
    mismatch_svc, _, mismatch_entitlement = _build_service(target=wf_enabled, requires_paid=True, has_paid=True)
    with pytest.raises(LogDeletionUnsupportedAppModeAppError):
        mismatch_svc.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.CONVERSATION
        )
    assert mismatch_entitlement.checked_tenants == []

    # Toggle disabled -> api disabled without querying billing.
    wf_disabled = AppLogDeletionTarget(
        tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow", enable_api_log_deletion=False
    )
    disabled_svc, _, disabled_entitlement = _build_service(target=wf_disabled, requires_paid=True, has_paid=True)
    with pytest.raises(LogDeletionApiDisabledAppError):
        disabled_svc.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.WORKFLOW
        )
    assert disabled_entitlement.checked_tenants == []

    # Cloud free plan with toggle enabled -> paid plan required.
    free_svc, _, free_entitlement = _build_service(target=wf_enabled, requires_paid=True, has_paid=False)
    with pytest.raises(LogDeletionPaidPlanRequiredAppError):
        free_svc.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.WORKFLOW
        )
    assert free_entitlement.checked_tenants == [_TENANT_ID]

    # Cloud paid plan with toggle enabled -> returns target.
    paid_svc, _, paid_entitlement = _build_service(target=wf_enabled, requires_paid=True, has_paid=True)
    assert (
        paid_svc.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.WORKFLOW
        )
        == wf_enabled
    )
    assert paid_entitlement.checked_tenants == [_TENANT_ID]

    # Self-hosted skips billing check.
    self_hosted_svc, _, self_hosted_entitlement = _build_service(target=wf_enabled, requires_paid=False, has_paid=False)
    assert (
        self_hosted_svc.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.WORKFLOW
        )
        == wf_enabled
    )
    assert self_hosted_entitlement.checked_tenants == []

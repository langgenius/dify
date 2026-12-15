"""Unit tests for per-app Service API log-deletion settings service, adapter, and repository."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import LogDeletionKind
from enums import CloudPlan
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
    LogDeletionAppNotFoundError,
    LogDeletionEntitlementUnavailableError,
    LogDeletionForbiddenError,
    LogDeletionUnsupportedAppModeAppError,
)
from services.log_deletion.settings_adapters import CloudLogDeletionEntitlementAdapter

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

    def get_target(self, *, tenant_id: str, app_id: str) -> AppLogDeletionTarget | None:
        if self.target is None or self.target.tenant_id != tenant_id or self.target.app_id != app_id:
            return None
        return self.target


@dataclass
class _FakeMemberRoles:
    role: str | None

    def get_role(self, *, tenant_id: str, account_id: str) -> str | None:
        del tenant_id, account_id
        return self.role


def _build_service(
    *, role: str | None = "owner", target: AppLogDeletionTarget | None = None
) -> AppApiLogDeletionSettingsService:
    return AppApiLogDeletionSettingsService(
        store=_FakeSettingsStore(target=target), member_roles=_FakeMemberRoles(role=role)
    )


def test_gray_setting_is_always_enabled_for_the_owner() -> None:
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow")
    service = _build_service(target=target)
    expected = AppApiLogDeletionSettings(app_id=_APP_ID, enable_api_log_deletion=True)
    assert service.get_settings(_context(), _APP_ID) == expected
    assert service.set_enabled(_context(), _APP_ID, enabled=True) == expected
    with pytest.raises(LogDeletionForbiddenError, match="cannot be disabled"):
        service.set_enabled(_context(), _APP_ID, enabled=False)
    assert service.get_settings(_context(), _APP_ID) == expected


@pytest.mark.parametrize("role", ["admin", "editor"])
def test_non_owner_cannot_view_or_change_the_toggle(role: str) -> None:
    """Deny non-owners access before consulting billing or persisting any changes."""
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow")
    service = _build_service(role=role, target=target)
    with pytest.raises(LogDeletionForbiddenError):
        service.get_settings(_context(), _APP_ID)
    with pytest.raises(LogDeletionForbiddenError):
        service.set_enabled(_context(), _APP_ID, enabled=True)
    with pytest.raises(LogDeletionForbiddenError):
        service.set_enabled(_context(), _APP_ID, enabled=False)


def test_service_rejects_missing_app_and_unsupported_mode() -> None:
    """Reject missing or unsupported targets even when the caller owns the workspace."""
    missing = _build_service(role="owner", target=None)
    with pytest.raises(LogDeletionAppNotFoundError):
        missing.get_settings(_context(), _APP_ID)
    with pytest.raises(LogDeletionAppNotFoundError):
        missing.set_enabled(_context(), _APP_ID, enabled=True)

    unsupported_target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="rag-pipeline")
    unsupported = _build_service(role="owner", target=unsupported_target)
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
) -> None:
    """Only visible apps and active memberships are returned by the read-only lookup."""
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

    repo = SQLAlchemyAppApiLogDeletionSettingsRepository(session_factory=sqlite_session_factory)

    assert repo.get_role(tenant_id=_TENANT_ID, account_id=_ACCOUNT_ID) == "owner"
    assert repo.get_role(tenant_id=_OTHER_TENANT_ID, account_id=_ACCOUNT_ID) is None
    assert repo.get_target(tenant_id=_OTHER_TENANT_ID, app_id=_APP_ID) is None
    assert repo.get_target(tenant_id=_TENANT_ID, app_id=hidden_app_id) is None

    target = repo.get_target(tenant_id=_TENANT_ID, app_id=_APP_ID)
    assert target == AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="advanced-chat")


def test_gray_service_api_access_enforces_application_and_mode() -> None:
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow")
    service = _build_service(target=target)
    with pytest.raises(LogDeletionAppNotFoundError):
        service.authorize_service_api_access(
            tenant_id=_OTHER_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.WORKFLOW
        )
    with pytest.raises(LogDeletionUnsupportedAppModeAppError):
        service.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.CONVERSATION
        )
    assert (
        service.authorize_service_api_access(
            tenant_id=_TENANT_ID, app_id=_APP_ID, expected_log_kind=LogDeletionKind.WORKFLOW
        )
        == target
    )

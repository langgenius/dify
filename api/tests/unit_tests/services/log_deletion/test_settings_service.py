"""Unit tests for per-app Service API log-deletion settings service, adapter, and repository."""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import sessionmaker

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
    LogDeletionPaidPlanRequiredAppError,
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


def _build_service(
    *,
    role: str | None = "owner",
    target: AppLogDeletionTarget | None = None,
    requires_paid: bool = True,
    has_paid: bool = True,
) -> tuple[AppApiLogDeletionSettingsService, MagicMock, MagicMock]:
    store = MagicMock()
    store.get_target.return_value = target

    def _set_enabled(*, tenant_id: str, app_id: str, enabled: bool, updated_by: str) -> AppApiLogDeletionSettings:
        del tenant_id, updated_by
        return AppApiLogDeletionSettings(app_id=app_id, enable_api_log_deletion=enabled)

    store.set_enabled.side_effect = _set_enabled
    member_roles = MagicMock()
    member_roles.get_role.return_value = role
    entitlement = MagicMock()
    entitlement.requires_paid_plan.return_value = requires_paid
    entitlement.has_paid_plan.return_value = has_paid
    service = AppApiLogDeletionSettingsService(store=store, member_roles=member_roles, entitlement=entitlement)
    return service, store, entitlement


def test_get_settings_returns_committed_toggle_for_privileged_member() -> None:
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="workflow", enable_api_log_deletion=False)
    service, _, _ = _build_service(role="admin", target=target)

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
    free_store.set_enabled.assert_not_called()
    free_entitlement.has_paid_plan.assert_called_once_with(tenant_id=_TENANT_ID)

    # Downgraded Cloud workspace CAN disable without hitting billing.
    disable_service, disable_store, disable_entitlement = _build_service(
        role="owner", target=target, requires_paid=True, has_paid=False
    )
    disabled = disable_service.set_enabled(_context(), _APP_ID, enabled=False)
    assert disabled == AppApiLogDeletionSettings(app_id=_APP_ID, enable_api_log_deletion=False)
    disable_entitlement.has_paid_plan.assert_not_called()
    disable_store.set_enabled.assert_called_once_with(
        tenant_id=_TENANT_ID, app_id=_APP_ID, enabled=False, updated_by=_ACCOUNT_ID
    )


def test_set_enabled_allows_self_hosted_without_paid_plan() -> None:
    target = AppLogDeletionTarget(tenant_id=_TENANT_ID, app_id=_APP_ID, mode="agent", enable_api_log_deletion=False)
    service, _, entitlement = _build_service(role="admin", target=target, requires_paid=False, has_paid=False)

    updated = service.set_enabled(_context(), _APP_ID, enabled=True)

    assert updated == AppApiLogDeletionSettings(app_id=_APP_ID, enable_api_log_deletion=True)
    entitlement.has_paid_plan.assert_not_called()


def test_service_rejects_missing_app_non_privileged_role_and_unsupported_mode() -> None:
    non_priv, _, _ = _build_service(role="editor")
    with pytest.raises(LogDeletionForbiddenError):
        non_priv.get_settings(_context(), _APP_ID)
    with pytest.raises(LogDeletionForbiddenError):
        non_priv.set_enabled(_context(), _APP_ID, enabled=True)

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


def test_sqlalchemy_settings_repository_enforces_workspace_and_hidden_agent_scope() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    try:
        cast(sa.Table, Tenant.__table__).create(engine)
        cast(sa.Table, TenantAccountJoin.__table__).create(engine)
        cast(sa.Table, App.__table__).create(engine)
        cast(sa.Table, Agent.__table__).create(engine)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)

        tenant = Tenant(name="Active Workspace")
        tenant.id = _TENANT_ID
        archived_tenant = Tenant(name="Archived Workspace", status=TenantStatus.ARCHIVE)
        archived_tenant.id = _OTHER_TENANT_ID
        join_active = TenantAccountJoin(tenant_id=_TENANT_ID, account_id=_ACCOUNT_ID, role=TenantAccountRole.OWNER)
        join_archived = TenantAccountJoin(
            tenant_id=_OTHER_TENANT_ID, account_id=_ACCOUNT_ID, role=TenantAccountRole.OWNER
        )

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

        with session_factory.begin() as session:
            session.add_all(
                [tenant, archived_tenant, join_active, join_archived, visible_app, hidden_app, hidden_agent]
            )

        repo = SQLAlchemyAppApiLogDeletionSettingsRepository(session_factory=session_factory)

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

        with session_factory() as session:
            reloaded = session.get(App, _APP_ID)
            assert reloaded is not None
            assert reloaded.enable_api_log_deletion is True
            assert reloaded.updated_by == _ACCOUNT_ID
    finally:
        engine.dispose()

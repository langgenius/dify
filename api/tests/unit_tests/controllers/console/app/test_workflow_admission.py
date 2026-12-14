"""Keep the existing workflow role, RBAC and app-mode admission policy."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from inspect import unwrap
from unittest.mock import create_autospec
from uuid import UUID

import pytest
from flask import Flask
from werkzeug.exceptions import Forbidden

from controllers.common.rbac import PlainApp, RBACCheck
from controllers.console import flask_admission
from controllers.console.app import workflow_admission
from controllers.console.app.error import AppNotFoundError, DraftWorkflowNotSync
from controllers.console.wraps import RBACPermission
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from models.account import TenantAccountRole
from services.agent.workflow_contracts import WorkflowAgentBindingStore
from services.app.console_service import ConsoleAppService
from services.entities.app_entities import AppReference
from services.errors.app import WorkflowHashNotEqualError
from services.workflow.console_service import ConsoleWorkflowService
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_account

APP_ID = UUID("11111111-1111-1111-1111-111111111111")


@dataclass
class Apps:
    console: ConsoleAppService


@dataclass
class Services:
    apps: Apps
    console_workflows: ConsoleWorkflowService[WorkflowAgentBindingStore]


def admission(permission: RBACPermission = RBACPermission.APP_VIEW_LAYOUT) -> Callable[..., object]:
    @workflow_admission.console_workflow_admission(permission=permission)
    def view(_self: object, context: RequestContext, app_id: UUID) -> object:
        workflows = workflow_admission.application_services().console_workflows
        if permission == RBACPermission.APP_RELEASE_AND_VERSION:
            return workflows.publish(context, str(app_id), marked_name="", marked_comment="")
        return workflows.published(context, str(app_id))

    return unwrap(view, stop=lambda layer: "inject_request_context" in layer.__code__.co_qualname)


@pytest.mark.parametrize(
    "permission",
    [
        RBACPermission.APP_VIEW_LAYOUT,
        RBACPermission.APP_RELEASE_AND_VERSION,
        RBACPermission.APP_EDIT,
        RBACPermission.APP_TEST_AND_RUN,
    ],
)
def test_rbac_checks_keep_admitted_tenant_and_app(
    app: Flask, monkeypatch: pytest.MonkeyPatch, permission: RBACPermission
) -> None:
    account = make_account(role=TenantAccountRole.NORMAL)
    apply_config_overrides(monkeypatch, RBAC_ENABLED=True)
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: AccountWithTenant(account, "tenant"))
    calls = []

    def deny(*, tenant_id: str, account_id: str, checks: Sequence[RBACCheck], path_args: dict[str, object]) -> None:
        calls.append(True)
        assert (tenant_id, account_id) == ("tenant", account.id)
        assert checks[0].scene == permission
        assert isinstance(checks[0].locator, PlainApp)
        assert path_args["app_id"] == APP_ID
        raise Forbidden()

    monkeypatch.setattr(flask_admission, "enforce_rbac_checks", deny)
    with app.test_request_context(), pytest.raises(Forbidden):
        admission(permission)(None, app_id=APP_ID)
    assert calls == [True]


@pytest.mark.parametrize("role", [TenantAccountRole.NORMAL, TenantAccountRole.DATASET_OPERATOR])
def test_readonly_role_is_rejected_before_use_case(
    app: Flask, monkeypatch: pytest.MonkeyPatch, role: TenantAccountRole
) -> None:
    apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
    monkeypatch.setattr(
        flask_admission, "current_account_with_tenant", lambda: AccountWithTenant(make_account(role=role), "tenant")
    )
    with app.test_request_context(), pytest.raises(Forbidden):
        admission()(None, app_id=APP_ID)


@pytest.mark.parametrize("mode", ["workflow", "advanced-chat", "chat"])
def test_context_is_stable_and_app_mode_is_checked(app: Flask, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
    account = make_account(role=TenantAccountRole.EDITOR)
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: AccountWithTenant(account, "tenant"))
    monkeypatch.setattr(flask_admission, "get_request_id", lambda: "request")
    monkeypatch.setattr(flask_admission, "get_trace_id", lambda: None)
    monkeypatch.setattr(flask_admission, "enforce_rbac_checks", lambda **_kwargs: None)
    apps = create_autospec(ConsoleAppService, instance=True)
    use_cases = create_autospec(ConsoleWorkflowService, instance=True)
    apps.get_reference.return_value = AppReference(str(APP_ID), "App", mode, None)
    use_cases.published.return_value = None
    services = Services(Apps(apps), use_cases)
    monkeypatch.setattr(workflow_admission, "application_services", lambda: services)
    with app.test_request_context(headers={"X-Trace-Id": "trace"}):
        if mode == "chat":
            with pytest.raises(AppNotFoundError):
                admission()(None, app_id=APP_ID)
            use_cases.published.assert_not_called()
        else:
            assert admission()(None, app_id=APP_ID) is None
            context, app_id = use_cases.published.call_args.args
            assert context == RequestContext("request", "trace", account.id, "tenant")
            assert app_id == str(APP_ID)


def test_revision_conflict_is_translated_to_existing_409(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
    monkeypatch.setattr(
        flask_admission,
        "current_account_with_tenant",
        lambda: AccountWithTenant(make_account(role=TenantAccountRole.EDITOR), "tenant"),
    )
    monkeypatch.setattr(flask_admission, "enforce_rbac_checks", lambda **_kwargs: None)
    apps = create_autospec(ConsoleAppService, instance=True)
    use_cases = create_autospec(ConsoleWorkflowService, instance=True)
    apps.get_reference.return_value = AppReference(str(APP_ID), "App", "workflow", None)
    use_cases.publish.side_effect = WorkflowHashNotEqualError()
    services = Services(Apps(apps), use_cases)
    monkeypatch.setattr(workflow_admission, "application_services", lambda: services)
    with app.test_request_context(json={}), pytest.raises(DraftWorkflowNotSync) as error:
        admission(RBACPermission.APP_RELEASE_AND_VERSION)(None, app_id=APP_ID)
    assert error.value.code == 409

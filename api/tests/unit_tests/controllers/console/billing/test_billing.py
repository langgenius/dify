from __future__ import annotations

import inspect
from collections.abc import Callable, Iterator
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from werkzeug.exceptions import Forbidden

from controllers.common.rbac import RBACPermission, Workspace
from controllers.console import flask_admission
from controllers.console.billing.billing import Invoices, Subscription, SubscriptionQuery
from controllers.console.billing.error import (
    AnnualDiscountActiveError,
    BillingOperationFailedError,
    BillingUnavailableError,
)
from enums import CloudPlan
from enums.account import TenantAccountRole
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from services.billing_client import billing
from services.enterprise.rbac_service import RBACService
from services.errors.billing import (
    UnknownErrorReason,
)
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.controllers.rbac_introspection import all_rbac_checks
from tests.helpers.unit.model_factories import make_account


def _admission_injector(method: Callable[..., object]) -> Callable[..., object]:
    current: Callable[..., object] = method
    while "inject_request_context" not in current.__code__.co_qualname:
        wrapped = vars(current).get("__wrapped__")
        assert callable(wrapped)
        current = wrapped
    return current


def _record_check_access(
    monkeypatch: pytest.MonkeyPatch,
    *,
    allowed: bool,
) -> list[tuple[str, str | None, str, str | None, str | None]]:
    calls: list[tuple[str, str | None, str, str | None, str | None]] = []

    def check(
        tenant_id: str,
        account_id: str | None,
        *,
        scene: str,
        resource_type: str | None = None,
        resource_id: str | None = None,
        language: str | None = None,
    ) -> bool:
        del language
        calls.append((tenant_id, account_id, scene, resource_type, resource_id))
        return allowed

    monkeypatch.setattr(RBACService.CheckAccess, "check", check)
    return calls


class TestBillingPortal:
    @pytest.fixture
    def app(self) -> Flask:
        app = Flask(__name__)
        app.config["TESTING"] = True
        return app

    @pytest.fixture
    def request_context(self) -> RequestContext:
        return RequestContext(
            request_id="request-1",
            trace_id="trace-1",
            account_id="account-1",
            active_workspace_id="tenant-1",
        )

    @pytest.fixture
    def billing_portal(self) -> MagicMock:
        return MagicMock()

    @pytest.fixture(autouse=True)
    def mock_application_services(self, billing_portal: MagicMock) -> Iterator[None]:
        with patch(
            "controllers.console.billing.billing.application_services",
            return_value=SimpleNamespace(billing_portal=billing_portal),
        ):
            yield

    def test_get_subscription_uses_admission_context_and_response_contract(
        self,
        app: Flask,
        request_context: RequestContext,
        billing_portal: MagicMock,
    ) -> None:
        resource = Subscription()
        method = unwrap(resource.get)
        query = SubscriptionQuery(plan=CloudPlan.PROFESSIONAL, interval="month")
        billing_portal.get_subscription.return_value = billing.GetSubscriptionPaymentLinkReply(
            url="https://billing.example.com/checkout"
        )

        with app.test_request_context("/billing/subscription"):
            result = method(resource, query, request_context)

        billing_portal.get_subscription.assert_called_once_with(
            request_context,
            plan=CloudPlan.PROFESSIONAL,
            interval="month",
        )
        assert result == {"url": "https://billing.example.com/checkout"}

    def test_get_invoices_uses_admission_context_and_response_contract(
        self,
        app: Flask,
        request_context: RequestContext,
        billing_portal: MagicMock,
    ) -> None:
        resource = Invoices()
        method = unwrap(resource.get)
        billing_portal.get_invoices.return_value = billing.GetInvoicesReply(url="https://billing.example.com/portal")

        with app.test_request_context("/billing/invoices"):
            result = method(resource, request_context)

        billing_portal.get_invoices.assert_called_once_with(request_context)
        assert result == {"url": "https://billing.example.com/portal"}

    def test_get_invoices_translates_unavailable_operation(
        self,
        app: Flask,
        request_context: RequestContext,
        billing_portal: MagicMock,
    ) -> None:
        resource = Invoices()
        method = unwrap(resource.get)
        billing_portal.get_invoices.side_effect = billing.BillingInvoiceUpstreamUnavailableError

        with app.test_request_context("/billing/invoices"):
            with pytest.raises(BillingUnavailableError) as exc_info:
                method(resource, request_context)

        assert exc_info.value.data == {
            "code": "billing_unavailable",
            "message": "This operation is temporarily unavailable. Please try again later.",
            "status": 503,
        }

    def test_get_subscription_translates_invalid_upstream_response(
        self,
        app: Flask,
        request_context: RequestContext,
        billing_portal: MagicMock,
    ) -> None:
        resource = Subscription()
        method = unwrap(resource.get)
        query = SubscriptionQuery(plan=CloudPlan.PROFESSIONAL, interval="month")
        billing_portal.get_subscription.side_effect = billing.BillingSubscriptionUpstreamInvalidResponseError

        with app.test_request_context("/billing/subscription"):
            with pytest.raises(BillingOperationFailedError) as exc_info:
                method(resource, query, request_context)

        assert exc_info.value.data == {
            "code": "billing_operation_failed",
            "message": "We couldn't complete this request. Please try again. If the problem persists, contact support.",
            "status": 502,
        }

    @pytest.mark.parametrize(
        ("error", "expected"),
        [
            (
                billing.BillingSubscriptionUpstreamInvalidResponseError(
                    status_code=409, reason="ANNUAL_DISCOUNT_ACTIVE"
                ),
                AnnualDiscountActiveError,
            ),
            (
                billing.BillingSubscriptionUpstreamInvalidResponseError(status_code=400, reason="MISSING_PLAN"),
                BillingOperationFailedError,
            ),
            (
                billing.BillingSubscriptionUpstreamUnavailableError(
                    status_code=500, reason="CREATE_SUBSCRIPTION_PAYMENT_LINK_FAILED"
                ),
                BillingUnavailableError,
            ),
            (
                billing.BillingSubscriptionUpstreamUnavailableError(status_code=429, reason="REQUEST_IN_PROGRESS"),
                BillingUnavailableError,
            ),
            (
                billing.BillingSubscriptionUpstreamInvalidResponseError(
                    status_code=409, reason=UnknownErrorReason("PLAN_SHIPPED_LATER")
                ),
                BillingOperationFailedError,
            ),
            (
                billing.BillingSubscriptionUpstreamUnavailableError(
                    status_code=503, reason=UnknownErrorReason("PLAN_SHIPPED_LATER")
                ),
                BillingUnavailableError,
            ),
            (billing.BillingSubscriptionUpstreamInvalidResponseError(status_code=400), BillingOperationFailedError),
            (billing.BillingSubscriptionUpstreamUnavailableError(), BillingUnavailableError),
        ],
    )
    def test_get_subscription_maps_upstream_errors(
        self,
        app: Flask,
        request_context: RequestContext,
        billing_portal: MagicMock,
        error: billing.BillingSubscriptionUpstreamError,
        expected: type[Exception],
    ) -> None:
        resource = Subscription()
        billing_portal.get_subscription.side_effect = error

        with app.test_request_context("/billing/subscription"), pytest.raises(expected) as exc_info:
            unwrap(resource.get)(
                resource, SubscriptionQuery(plan=CloudPlan.PROFESSIONAL, interval="month"), request_context
            )

        assert exc_info.value.__cause__ is error

    @pytest.mark.parametrize(
        ("error", "expected"),
        [
            (
                billing.BillingInvoiceUpstreamInvalidResponseError(status_code=400, reason="INVALID_INVOICE_REQUEST"),
                BillingOperationFailedError,
            ),
            (
                billing.BillingInvoiceUpstreamUnavailableError(status_code=500, reason="CREATE_INVOICE_PORTAL_FAILED"),
                BillingUnavailableError,
            ),
            (
                billing.BillingInvoiceUpstreamInvalidResponseError(
                    status_code=409, reason=UnknownErrorReason("INVOICE_SHIPPED_LATER")
                ),
                BillingOperationFailedError,
            ),
            (billing.BillingInvoiceUpstreamUnavailableError(status_code=502), BillingUnavailableError),
        ],
    )
    def test_get_invoices_maps_every_reason_to_a_generic_billing_error(
        self,
        app: Flask,
        request_context: RequestContext,
        billing_portal: MagicMock,
        error: billing.BillingInvoiceUpstreamError,
        expected: type[Exception],
    ) -> None:
        resource = Invoices()
        billing_portal.get_invoices.side_effect = error

        with app.test_request_context("/billing/invoices"), pytest.raises(expected) as exc_info:
            unwrap(resource.get)(resource, request_context)

        assert exc_info.value.__cause__ is error

    @pytest.mark.parametrize(
        ("method", "expected_scene"),
        [
            (Subscription.get, RBACPermission.BILLING_MANAGE),
            (Invoices.get, RBACPermission.BILLING_SUBSCRIPTION_MANAGE),
        ],
    )
    def test_billing_endpoints_declare_roles_and_workspace_rbac_checks(
        self,
        method: Callable[..., object],
        expected_scene: RBACPermission,
    ) -> None:
        allowed_roles = inspect.getclosurevars(_admission_injector(method)).nonlocals["allowed_roles"]
        assert allowed_roles == frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN})
        assert [(check.scene, type(check.locator)) for check in all_rbac_checks(method)] == [
            (expected_scene, Workspace)
        ]

    @pytest.mark.parametrize("method", [Subscription.get, Invoices.get])
    @pytest.mark.parametrize("role", [TenantAccountRole.EDITOR, TenantAccountRole.NORMAL])
    def test_billing_endpoints_reject_non_manager_when_rbac_is_disabled(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        billing_portal: MagicMock,
        method: Callable[..., object],
        role: TenantAccountRole,
    ) -> None:
        account = make_account(name="Member", email="member@example.com", role=role)
        apply_config_overrides(monkeypatch, RBAC_ENABLED=False)
        monkeypatch.setattr(
            flask_admission,
            "current_account_with_tenant",
            lambda: AccountWithTenant(account=account, tenant_id="tenant-1"),
        )

        with app.test_request_context(), pytest.raises(Forbidden):
            _admission_injector(method)(None)

        billing_portal.get_subscription.assert_not_called()
        billing_portal.get_invoices.assert_not_called()

    @pytest.mark.parametrize(
        ("method", "expected_scene", "path"),
        [
            (Subscription.get, RBACPermission.BILLING_MANAGE, "/billing/subscription?plan=professional&interval=month"),
            (Invoices.get, RBACPermission.BILLING_SUBSCRIPTION_MANAGE, "/billing/invoices"),
        ],
    )
    def test_billing_endpoints_reject_unauthorized_member_when_rbac_is_enabled(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        billing_portal: MagicMock,
        method: Callable[..., object],
        expected_scene: RBACPermission,
        path: str,
    ) -> None:
        account = make_account(name="Member", email="member@example.com", role=TenantAccountRole.NORMAL)
        apply_config_overrides(monkeypatch, RBAC_ENABLED=True)
        monkeypatch.setattr(
            flask_admission,
            "current_account_with_tenant",
            lambda: AccountWithTenant(account=account, tenant_id="tenant-1"),
        )
        check_calls = _record_check_access(monkeypatch, allowed=False)

        with app.test_request_context(path), pytest.raises(Forbidden):
            _admission_injector(method)(None)

        assert check_calls == [("tenant-1", "account-1", expected_scene, None, None)]
        billing_portal.get_subscription.assert_not_called()
        billing_portal.get_invoices.assert_not_called()

    @pytest.mark.parametrize(
        ("resource_cls", "expected_scene", "path", "select_service_method"),
        [
            (
                Subscription,
                RBACPermission.BILLING_MANAGE,
                "/billing/subscription?plan=professional&interval=month",
                lambda portal: portal.get_subscription,
            ),
            (
                Invoices,
                RBACPermission.BILLING_SUBSCRIPTION_MANAGE,
                "/billing/invoices",
                lambda portal: portal.get_invoices,
            ),
        ],
    )
    def test_billing_endpoints_allow_authorized_member_when_rbac_is_enabled(
        self,
        app: Flask,
        monkeypatch: pytest.MonkeyPatch,
        billing_portal: MagicMock,
        resource_cls: type[Subscription] | type[Invoices],
        expected_scene: RBACPermission,
        path: str,
        select_service_method: Callable[[MagicMock], MagicMock],
    ) -> None:
        account = make_account(name="Member", email="member@example.com", role=TenantAccountRole.NORMAL)
        apply_config_overrides(monkeypatch, RBAC_ENABLED=True)
        monkeypatch.setattr(
            flask_admission,
            "current_account_with_tenant",
            lambda: AccountWithTenant(account=account, tenant_id="tenant-1"),
        )
        check_calls = _record_check_access(monkeypatch, allowed=True)
        billing_portal.get_subscription.return_value = billing.GetSubscriptionPaymentLinkReply(
            url="https://billing.example.com/checkout"
        )
        billing_portal.get_invoices.return_value = billing.GetInvoicesReply(url="https://billing.example.com/portal")

        with app.test_request_context(path):
            result = _admission_injector(resource_cls.get)(resource_cls())

        assert check_calls == [("tenant-1", "account-1", expected_scene, None, None)]
        select_service_method(billing_portal).assert_called_once()
        assert isinstance(result, dict)
        assert "url" in result

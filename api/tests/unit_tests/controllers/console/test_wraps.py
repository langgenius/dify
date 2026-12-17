import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from types import SimpleNamespace
from typing import override
from unittest.mock import MagicMock, patch

import pytest
from flask import Blueprint, Flask, g
from flask_login import LoginManager, UserMixin
from flask_restx import Api, Namespace, Resource
from pydantic import BaseModel
from sqlalchemy import Engine, event, insert, select
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from werkzeug.exceptions import HTTPException

from controllers.common.rbac import RBAC_CHECKS_ATTR, DatasetId, PlainApp, RBACCheck, Workspace
from controllers.console import api as console_api
from controllers.console import flask_admission
from controllers.console import wraps as wraps_module
from controllers.console.error import (
    NotInitValidateError,
    NotSetupError,
    PaidPlanRequiredError,
    UnauthorizedAndForceLogout,
)
from controllers.console.workspace.error import AccountNotInitializedError
from controllers.console.wraps import (
    RBACPermission,
    RBACResourceScope,
    _is_setup_completed,
    account_initialization_required,
    check_cloud_edition_billing_knowledge_limit,
    check_knowledge_rate_limit,
    cloud_edition_billing_knowledge_limit_check,
    cloud_edition_billing_paid_plan_required,
    cloud_edition_billing_resource_check,
    cloud_utm_record,
    enterprise_license_required,
    evaluation_edition_required,
    evaluation_paid_plan_required,
    is_admin_or_owner_required,
    local_plugin_package_paid_plan_required,
    model_validate,
    only_edition_cloud,
    only_edition_enterprise,
    only_edition_self_hosted,
    plugin_debugging_paid_plan_required,
    rbac_permission_required,
    setup_required,
    validate_request,
    with_current_tenant_id,
    with_current_user,
    with_current_user_id,
)
from enums import CloudPlan, DeploymentEdition
from libs.external_api import ExternalApi, register_external_error_handlers
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from machinery.errors import ActiveWorkspaceRequiredError
from models import Account, DifySetup, Tenant
from models.account import AccountStatus, TenantAccountRole
from models.dataset import RateLimitLog
from services.entities.feature_entities import KnowledgeRateLimitModel, LicenseStatus
from services.errors.billing import BillingUpstreamUnavailableError
from services.knowledge_rate_limit_service import enforce_knowledge_rate_limit
from tests.helpers.unit.config_override import config_overrides_context


@pytest.fixture(autouse=True)
def reset_setup_required_cache():
    """Keep setup_required's process cache isolated across unit tests."""
    _is_setup_completed.reset_success()


@pytest.fixture(autouse=True)
def _application_services(monkeypatch: pytest.MonkeyPatch) -> None:
    class FeatureQueries:
        @staticmethod
        def get_workspace_features(workspace_id: str):
            return wraps_module.FeatureService.get_features(workspace_id, exclude_vector_space=True)

        @staticmethod
        def get_workspace_vector_space(workspace_id: str):
            return wraps_module.FeatureService.get_vector_space(workspace_id)

    monkeypatch.setattr(
        wraps_module,
        "application_services",
        lambda: SimpleNamespace(feature_queries=FeatureQueries()),
    )


@pytest.fixture(autouse=True)
def _wraps_config(config_overrides: Callable[..., None]) -> None:
    config_overrides(
        RBAC_ENABLED=True,
        DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
        INIT_PASSWORD="",
    )


class MockUser(UserMixin):
    """Simple User class for testing."""

    def __init__(self, user_id: str):
        self.id = user_id
        self.current_tenant_id = "tenant123"

    @override
    def get_id(self) -> str:
        return self.id


def make_account(account_id: str = "account-1") -> Account:
    account = Account(
        name="Test Account",
        email=f"{account_id}@example.com",
        status=AccountStatus.ACTIVE,
    )
    account.id = account_id
    account.role = TenantAccountRole.OWNER
    return account


def create_app_with_login():
    """Create a Flask app with LoginManager configured."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "test-secret-key"

    login_manager = LoginManager()
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str):
        return MockUser(user_id)

    return app


class TestAccountInitialization:
    """Test account initialization decorator"""

    def test_should_allow_initialized_account(self):
        """Test that initialized accounts can access protected views"""
        # Arrange
        mock_user = MagicMock()
        mock_user.status = AccountStatus.ACTIVE

        @account_initialization_required
        def protected_view():
            return "success"

        # Act
        with patch("controllers.console.wraps.current_account_with_tenant", return_value=(mock_user, "tenant123")):
            result = protected_view()

        # Assert
        assert result == "success"

    def test_should_reject_uninitialized_account(self):
        """Test that uninitialized accounts raise AccountNotInitializedError"""
        # Arrange
        mock_user = MagicMock()
        mock_user.status = AccountStatus.UNINITIALIZED

        @account_initialization_required
        def protected_view():
            return "success"

        # Act & Assert
        with patch("controllers.console.wraps.current_account_with_tenant", return_value=(mock_user, "tenant123")):
            with pytest.raises(AccountNotInitializedError):
                protected_view()


class TestCurrentContextInjection:
    """Test request context injection decorators."""

    def test_console_maps_missing_active_workspace_to_safe_internal_error(self):
        handler = next(
            handler
            for error_type, handler in console_api.error_handlers.items()
            if error_type is ActiveWorkspaceRequiredError
        )

        with Flask(__name__).app_context():
            body, status = handler(ActiveWorkspaceRequiredError())

        assert status == 500
        assert body == {
            "code": "active_workspace_required",
            "message": "Internal Server Error",
            "status": 500,
        }

    def test_console_account_admission_injects_request_context(self):
        current_user = make_account()

        with (
            patch(
                "controllers.console.flask_admission.setup_required", side_effect=lambda view: view
            ) as setup_required,
            patch(
                "controllers.console.flask_admission.login_required", side_effect=lambda view: view
            ) as login_required,
            patch(
                "controllers.console.flask_admission.account_initialization_required", side_effect=lambda view: view
            ) as account_initialization_required,
            patch(
                "controllers.console.flask_admission.current_account_with_tenant",
                return_value=AccountWithTenant(account=current_user, tenant_id="tenant-123"),
            ),
            patch("controllers.console.flask_admission.get_request_id", return_value="request-1"),
            patch("controllers.console.flask_admission.get_trace_id", return_value="trace-1"),
        ):

            class Handler:
                @flask_admission.console_account_admission()
                def get(self, request_context: RequestContext):
                    return request_context

            with Flask(__name__).test_request_context():
                result = Handler().get()

        assert result == RequestContext(
            request_id="request-1",
            trace_id="trace-1",
            account_id=current_user.id,
            active_workspace_id="tenant-123",
        )
        setup_required.assert_called_once()
        login_required.assert_called_once()
        account_initialization_required.assert_called_once()

    @pytest.mark.parametrize(
        ("status", "admitted"),
        [(AccountStatus.ACTIVE, True), (AccountStatus.UNINITIALIZED, False)],
    )
    def test_console_account_admission_without_active_workspace(self, status: AccountStatus, admitted: bool):
        current_user = make_account()
        current_user.status = status

        with (
            patch("controllers.console.flask_admission.setup_required", side_effect=lambda view: view),
            patch(
                "controllers.console.flask_admission.login_required_allowing_disabled_member",
                side_effect=lambda view: view,
            ),
            patch(
                "controllers.console.flask_admission.account_initialization_required", side_effect=lambda view: view
            ) as account_initialization_required,
            patch(
                "controllers.console.flask_admission.current_account_with_tenant_optional",
                return_value=(current_user, None),
            ),
            patch("controllers.console.flask_admission.current_account_with_tenant") as with_tenant,
            patch("controllers.console.flask_admission.get_request_id", return_value="request-1"),
            patch("controllers.console.flask_admission.get_trace_id", return_value="trace-1"),
        ):

            class Handler:
                @flask_admission.console_account_admission(require_active_workspace=False)
                def get(self, request_context: RequestContext):
                    return request_context

            with Flask(__name__).test_request_context():
                if admitted:
                    result = Handler().get()
                    assert result.account_id == current_user.id
                    assert result.active_workspace_id == ""
                else:
                    with pytest.raises(AccountNotInitializedError):
                        Handler().get()

        with_tenant.assert_not_called()
        account_initialization_required.assert_not_called()

    def test_console_account_admission_without_active_workspace_rejects_role_checks(self):
        with pytest.raises(ValueError, match="active workspace"):
            flask_admission.console_account_admission(
                require_active_workspace=False, allowed_roles=frozenset({TenantAccountRole.OWNER})
            )

    def test_console_email_registration_admission_checks_features_once(self):
        with (
            patch(
                "controllers.console.flask_admission.setup_required", side_effect=lambda view: view
            ) as setup_required,
            patch(
                "controllers.console.flask_admission.SystemFeatureService.is_email_password_login_enabled",
                return_value=True,
            ) as is_email_password_login_enabled,
            patch(
                "controllers.console.flask_admission.SystemFeatureService.is_registration_allowed",
                return_value=True,
            ) as is_registration_allowed,
        ):

            class Handler:
                @flask_admission.console_email_registration_admission
                def post(self):
                    return "ok"

            with Flask(__name__).test_request_context():
                result = Handler().post()

        assert result == "ok"
        setup_required.assert_called_once()
        is_email_password_login_enabled.assert_called_once_with()
        is_registration_allowed.assert_called_once_with()

    @pytest.mark.parametrize(
        ("enable_email_password_login", "is_allow_register"),
        [
            pytest.param(False, True, id="password-login-disabled"),
            pytest.param(True, False, id="registration-disabled"),
        ],
    )
    def test_console_email_registration_admission_rejects_disabled_features(
        self,
        enable_email_password_login: bool,
        is_allow_register: bool,
    ) -> None:
        with (
            patch("controllers.console.flask_admission.setup_required", side_effect=lambda view: view),
            patch(
                "controllers.console.flask_admission.SystemFeatureService.is_email_password_login_enabled",
                return_value=enable_email_password_login,
            ),
            patch(
                "controllers.console.flask_admission.SystemFeatureService.is_registration_allowed",
                return_value=is_allow_register,
            ),
        ):

            class Handler:
                @flask_admission.console_email_registration_admission
                def post(self):
                    return "ok"

            with Flask(__name__).test_request_context(), pytest.raises(HTTPException) as exc_info:
                Handler().post()

        assert exc_info.value.code == 403

    def test_console_account_admission_preserves_route_kwarg_named_request_context(self):
        current_user = make_account()

        with (
            patch("controllers.console.flask_admission.setup_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.login_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.account_initialization_required", side_effect=lambda view: view),
            patch(
                "controllers.console.flask_admission.current_account_with_tenant",
                return_value=AccountWithTenant(account=current_user, tenant_id="tenant-123"),
            ),
            patch("controllers.console.flask_admission.get_request_id", return_value="request-1"),
            patch("controllers.console.flask_admission.get_trace_id", return_value="trace-1"),
        ):

            class Handler:
                @flask_admission.console_account_admission()
                def get(self, admission_context: RequestContext, request_context: str):
                    return admission_context, request_context

            with Flask(__name__).test_request_context():
                admission_context, route_value = Handler().get(request_context="route-value")

        assert admission_context.active_workspace_id == "tenant-123"
        assert route_value == "route-value"

    def test_console_account_admission_enforces_legacy_workspace_roles(self):
        current_user = make_account()
        current_user.role = TenantAccountRole.NORMAL

        with (
            patch("controllers.console.flask_admission.setup_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.login_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.account_initialization_required", side_effect=lambda view: view),
            config_overrides_context(RBAC_ENABLED=False),
            patch(
                "controllers.console.flask_admission.current_account_with_tenant",
                return_value=AccountWithTenant(account=current_user, tenant_id="tenant-123"),
            ),
        ):

            class Handler:
                @flask_admission.console_account_admission(
                    allowed_roles=frozenset({TenantAccountRole.ADMIN, TenantAccountRole.OWNER})
                )
                def get(self, request_context: RequestContext):
                    return request_context

            with Flask(__name__).test_request_context(), pytest.raises(HTTPException) as exc_info:
                Handler().get()

        assert exc_info.value.code == 403

    def test_console_account_admission_enforces_declared_rbac_requirement(self):
        current_user = make_account()

        with (
            patch("controllers.console.flask_admission.setup_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.login_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.account_initialization_required", side_effect=lambda view: view),
            config_overrides_context(RBAC_ENABLED=True),
            patch(
                "controllers.console.flask_admission.current_account_with_tenant",
                return_value=AccountWithTenant(account=current_user, tenant_id="tenant-123"),
            ),
            patch("controllers.console.flask_admission.get_request_id", return_value="request-1"),
            patch("controllers.console.flask_admission.get_trace_id", return_value=None),
            patch("controllers.console.flask_admission.enforce_rbac_checks") as enforce_rbac_checks,
        ):

            class Handler:
                @flask_admission.console_account_admission(
                    allowed_roles=frozenset({TenantAccountRole.ADMIN, TenantAccountRole.OWNER}),
                    rbac_checks=[RBACCheck(RBACPermission.CREDENTIAL_CREATE, Workspace())],
                )
                def post(self, request_context: RequestContext):
                    return request_context

            with Flask(__name__).test_request_context(headers={"X-Trace-Id": "trace-1"}):
                result = Handler().post()

        assert isinstance(result, RequestContext)
        assert result.active_workspace_id == "tenant-123"
        assert result.trace_id == "trace-1"
        enforce_rbac_checks.assert_called_once()
        call_kwargs = enforce_rbac_checks.call_args.kwargs
        assert call_kwargs["tenant_id"] == "tenant-123"
        assert call_kwargs["account_id"] == current_user.id
        assert call_kwargs["path_args"] == {}
        (check,) = call_kwargs["checks"]
        assert check.scene is RBACPermission.CREDENTIAL_CREATE
        assert isinstance(check.locator, Workspace)

    def test_console_account_admission_can_admit_uninitialized_accounts(self):
        current_user = make_account()

        with (
            patch("controllers.console.flask_admission.setup_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.login_required", side_effect=lambda view: view),
            patch(
                "controllers.console.flask_admission.account_initialization_required",
                side_effect=lambda view: view,
            ) as account_initialization_required,
            patch(
                "controllers.console.flask_admission.current_account_with_tenant",
                return_value=AccountWithTenant(account=current_user, tenant_id="tenant-123"),
            ),
        ):

            class Handler:
                @flask_admission.console_account_admission(require_initialized=False)
                def post(self, request_context: RequestContext):
                    return request_context

            with Flask(__name__).test_request_context():
                result = Handler().post()

        assert isinstance(result, RequestContext)
        assert result.account_id == current_user.id
        account_initialization_required.assert_not_called()

    def test_console_account_admission_declares_optional_change_email_gate(self):
        with (
            patch("controllers.console.flask_admission.setup_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.login_required", side_effect=lambda view: view),
            patch("controllers.console.flask_admission.account_initialization_required", side_effect=lambda view: view),
            patch(
                "controllers.console.flask_admission.enable_change_email",
                side_effect=lambda view: view,
            ) as change_email_enabled,
        ):

            class Handler:
                @flask_admission.console_account_admission(require_change_email_enabled=True)
                def get(self, request_context: RequestContext):
                    return request_context

        change_email_enabled.assert_called_once()

    def test_with_current_tenant_id_injects_tenant_id(self):
        class Handler:
            @with_current_tenant_id
            def get(self, current_tenant_id: str):
                return current_tenant_id

        with patch("controllers.console.wraps.current_account_with_tenant", return_value=(MagicMock(), "tenant-123")):
            assert Handler().get() == "tenant-123"

    def test_with_current_user_injects_account(self):
        current_user = make_account()

        class Handler:
            @with_current_user
            def get(self, injected_user):
                return injected_user

        with patch("controllers.console.wraps.current_account_with_tenant", return_value=(current_user, "tenant-123")):
            assert Handler().get() is current_user

    def test_with_current_user_id_injects_user_id_string(self):
        current_user = make_account("user-42")

        class Handler:
            @with_current_user_id
            def get(self, current_user_id: str):
                return current_user_id

        with patch("controllers.console.wraps.current_account_with_tenant", return_value=(current_user, "tenant-123")):
            result = Handler().get()
            assert result == "user-42"
            assert isinstance(result, str)

    def test_stacked_current_context_injectors_preserve_argument_order(self):
        current_user = make_account()

        class Handler:
            @with_current_user
            @with_current_tenant_id
            def get(self, current_tenant_id: str, injected_user):
                return current_tenant_id, injected_user

        with patch("controllers.console.wraps.current_account_with_tenant", return_value=(current_user, "tenant-123")):
            assert Handler().get() == ("tenant-123", current_user)

    def test_stacked_user_id_and_tenant_id_injectors(self):
        current_user = make_account("user-99")

        class Handler:
            @with_current_user_id
            @with_current_tenant_id
            def get(self, current_tenant_id: str, current_user_id: str):
                return current_user_id, current_tenant_id

        with patch("controllers.console.wraps.current_account_with_tenant", return_value=(current_user, "tenant-456")):
            assert Handler().get() == ("user-99", "tenant-456")


class TestRbacPermissionRequired:
    """Test enterprise RBAC decorator."""

    def test_keeps_swagger_docs_but_not_rbac_checks_of_the_wrapped_view(self):
        def view(**kwargs):
            return "ok"

        inner_checks = (RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),)
        view.__apidoc__ = {"responses": {"404": ("Missing", None, {})}}  # type: ignore[attr-defined]
        setattr(view, RBAC_CHECKS_ATTR, inner_checks)

        guarded = rbac_permission_required(RBACCheck(RBACPermission.APP_DELETE, PlainApp()))(view)

        assert guarded.__apidoc__ == view.__apidoc__  # type: ignore[attr-defined]
        assert guarded.__dict__[RBAC_CHECKS_ATTR] != inner_checks

    def test_resource_scoped_check_uses_resource_id(self):
        current_user = make_account("account-1")

        @rbac_permission_required(RBACCheck(RBACPermission.APP_DELETE, PlainApp()))
        def protected_view(**kwargs):
            return "ok"

        with (
            Flask(__name__).test_request_context("/"),
            patch(
                "controllers.common.wraps.current_account_with_tenant",
                return_value=(current_user, "tenant-1"),
            ),
            patch("controllers.common.rbac.locators.agent_binding", return_value=None) as mock_binding,
            patch("controllers.common.rbac.locators.PlainApp.owner_id", return_value=None) as mock_owner,
            patch("controllers.common.rbac.checks.RBACService.CheckAccess.check", return_value=True) as mock_check,
        ):
            assert protected_view(app_id="app-123") == "ok"

        mock_binding.assert_called_once_with("tenant-1", "app-123")
        mock_owner.assert_called_once()
        mock_check.assert_called_once_with(
            "tenant-1",
            "account-1",
            scene=RBACPermission.APP_DELETE,
            resource_type=RBACResourceScope.APP,
            resource_id="app-123",
        )

    def test_workspace_scoped_check_skips_resource_id_extraction(self):
        current_user = make_account("account-2")

        @rbac_permission_required(RBACCheck(RBACPermission.DATASET_CREATE_AND_MANAGEMENT, Workspace()))
        def protected_view():
            return "ok"

        with (
            Flask(__name__).test_request_context("/"),
            patch(
                "controllers.common.wraps.current_account_with_tenant",
                return_value=(current_user, "tenant-2"),
            ),
            patch("controllers.common.rbac.locators.DatasetId.owner_id") as mock_owner,
            patch("controllers.common.rbac.checks.RBACService.CheckAccess.check", return_value=True) as mock_check,
        ):
            assert protected_view() == "ok"

        mock_owner.assert_not_called()
        mock_check.assert_called_once_with(
            "tenant-2",
            "account-2",
            scene=RBACPermission.DATASET_CREATE_AND_MANAGEMENT,
            resource_type=None,
            resource_id=None,
        )

    def test_workspace_scene_omits_resource_type(self):
        current_user = make_account("account-3")

        @rbac_permission_required(RBACCheck(RBACPermission.WORKSPACE_ROLE_MANAGE, Workspace()))
        def protected_view():
            return "ok"

        with (
            patch(
                "controllers.common.wraps.current_account_with_tenant",
                return_value=(current_user, "tenant-3"),
            ),
            patch("controllers.common.rbac.checks.RBACService.CheckAccess.check", return_value=True) as mock_check,
        ):
            assert protected_view() == "ok"

        mock_check.assert_called_once_with(
            "tenant-3",
            "account-3",
            scene="workspace_role_manage",
            resource_type=None,
            resource_id=None,
        )

    def test_resource_owned_app_skips_rbac_check(self):
        current_user = make_account("account-4")

        @rbac_permission_required(RBACCheck(RBACPermission.APP_DELETE, PlainApp()))
        def protected_view(**kwargs):
            return "ok"

        with (
            Flask(__name__).test_request_context("/"),
            patch(
                "controllers.common.wraps.current_account_with_tenant",
                return_value=(current_user, "tenant-4"),
            ),
            patch("controllers.common.rbac.locators.agent_binding", return_value=None),
            patch("controllers.common.rbac.locators.PlainApp.owner_id", return_value="account-4") as mock_owner,
            patch("controllers.common.rbac.checks.RBACService.CheckAccess.check") as mock_check,
        ):
            assert protected_view(app_id="app-123") == "ok"

        mock_owner.assert_called_once()
        mock_check.assert_not_called()

    def test_resource_owned_dataset_skips_rbac_check(self):
        current_user = make_account("account-5")

        @rbac_permission_required(RBACCheck(RBACPermission.DATASET_EDIT, DatasetId()))
        def protected_view(**kwargs):
            return "ok"

        with (
            Flask(__name__).test_request_context("/"),
            patch(
                "controllers.common.wraps.current_account_with_tenant",
                return_value=(current_user, "tenant-5"),
            ),
            patch("controllers.common.rbac.locators.DatasetId.owner_id", return_value="account-5") as mock_owner,
            patch("controllers.common.rbac.checks.RBACService.CheckAccess.check") as mock_check,
        ):
            assert protected_view(dataset_id="dataset-123") == "ok"

        mock_owner.assert_called_once()
        mock_check.assert_not_called()

    def test_legacy_admin_decorator_noops_when_rbac_enabled(self):
        @is_admin_or_owner_required
        def protected_view():
            return "ok"

        assert protected_view() == "ok"


class TestModelValidationInjection:
    """Test request model validation decorator."""

    class Payload(BaseModel):
        name: str
        count: int

    def test_should_inject_payload_from_json_body(self):
        app = Flask(__name__)

        class Handler:
            @model_validate(TestModelValidationInjection.Payload)
            def post(self, payload: TestModelValidationInjection.Payload, item_id: str):
                return payload, item_id

        with app.test_request_context("/items/item-1", method="POST", json={"name": "alpha", "count": "2"}):
            payload, item_id = Handler().post(item_id="item-1")

        assert payload == self.Payload(name="alpha", count=2)
        assert item_id == "item-1"

    def test_should_inject_payload_from_query_params(self):
        app = Flask(__name__)

        class Handler:
            @model_validate(TestModelValidationInjection.Payload)
            def get(self, payload: TestModelValidationInjection.Payload):
                return payload

        with app.test_request_context("/items?name=alpha&count=2", method="GET"):
            payload = Handler().get()

        assert payload == self.Payload(name="alpha", count=2)

    def test_should_inject_delete_payload_from_query_params(self):
        app = Flask(__name__)

        class Handler:
            @model_validate(TestModelValidationInjection.Payload)
            def delete(self, payload: TestModelValidationInjection.Payload):
                return payload

        with app.test_request_context("/items?name=alpha&count=2", method="DELETE"):
            payload = Handler().delete()

        assert payload == self.Payload(name="alpha", count=2)

    def test_should_inject_delete_payload_from_json_body(self):
        app = Flask(__name__)

        class Handler:
            @model_validate(TestModelValidationInjection.Payload)
            def delete(self, payload: TestModelValidationInjection.Payload):
                return payload

        with app.test_request_context("/items", method="DELETE", json={"name": "alpha", "count": 2}):
            payload = Handler().delete()

        assert payload == self.Payload(name="alpha", count=2)

    def test_should_prefer_delete_query_params_over_json_body(self):
        app = Flask(__name__)

        class Handler:
            @model_validate(TestModelValidationInjection.Payload)
            def delete(self, payload: TestModelValidationInjection.Payload):
                return payload

        with app.test_request_context(
            "/items?name=alpha&count=2",
            method="DELETE",
            json={"name": "beta", "count": 9},
        ):
            payload = Handler().delete()

        assert payload == self.Payload(name="alpha", count=2)

    def test_should_raise_unprocessable_entity_for_invalid_payload(self):
        app = Flask(__name__)

        class Handler:
            @model_validate(TestModelValidationInjection.Payload)
            def post(self, payload: TestModelValidationInjection.Payload):
                return payload

        with app.test_request_context("/items", method="POST", json={"name": "alpha"}):
            with pytest.raises(HTTPException) as exc_info:
                Handler().post()

        assert exc_info.value.code == 422
        assert exc_info.value.description is not None
        assert "count" in exc_info.value.description


class TestValidateRequest:
    class Payload(BaseModel):
        token: dict[str, str]

    @pytest.mark.parametrize("http_method", ["POST", "PUT"])
    def test_rejected_input_is_redacted_from_response_and_logs(
        self, caplog: pytest.LogCaptureFixture, http_method: str
    ) -> None:
        secret = "submitted-private-token-should-never-appear"
        app = Flask(__name__)
        api = Api(app)
        register_external_error_handlers(api)
        payload_model = self.Payload

        class Endpoint(Resource):
            def post(self) -> object:
                return validate_request(payload_model).model_dump()

            put = post

        api.add_resource(Endpoint, "/items")
        response = app.test_client().open("/items", method=http_method, json={"token": secret})

        assert response.status_code == 422
        assert "token" in response.get_data(as_text=True)
        assert secret not in response.get_data(as_text=True)
        assert secret not in caplog.text


class TestEditionChecks:
    """Test edition-specific decorators"""

    def test_only_edition_cloud_allows_cloud_edition(self, config_overrides: Callable[..., None]):
        """Test cloud edition decorator allows CLOUD edition"""

        # Arrange
        @only_edition_cloud
        def cloud_view():
            return "cloud_success"

        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        result = cloud_view()

        # Assert
        assert result == "cloud_success"

    def test_only_edition_cloud_rejects_other_editions(self):
        """Test cloud edition decorator rejects non-CLOUD editions"""
        # Arrange
        app = Flask(__name__)

        @only_edition_cloud
        def cloud_view():
            return "cloud_success"

        # Act & Assert
        with app.test_request_context():
            with pytest.raises(HTTPException) as exc_info:
                cloud_view()
            assert exc_info.value.code == 404

    def test_only_edition_enterprise_allows_enterprise_edition(self, config_overrides: Callable[..., None]):
        """Test enterprise edition decorator allows the ENTERPRISE edition."""

        # Arrange
        @only_edition_enterprise
        def enterprise_view():
            return "enterprise_success"

        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE)
        result = enterprise_view()

        # Assert
        assert result == "enterprise_success"

    def test_only_edition_self_hosted_allows_self_hosted(self):
        """Test self-hosted edition decorator allows the COMMUNITY edition."""

        # Arrange
        @only_edition_self_hosted
        def self_hosted_view():
            return "self_hosted_success"

        result = self_hosted_view()

        # Assert
        assert result == "self_hosted_success"

    @pytest.mark.parametrize(
        "edition",
        [DeploymentEdition.ENTERPRISE, DeploymentEdition.CLOUD],
    )
    def test_evaluation_edition_required_allows_supported_editions(
        self,
        config_overrides: Callable[..., None],
        edition: DeploymentEdition,
    ) -> None:
        @evaluation_edition_required
        def evaluation_view():
            return "evaluation_success"

        config_overrides(DEPLOYMENT_EDITION=edition, ENABLE_EVALUATION=True)

        assert evaluation_view() == "evaluation_success"

    @pytest.mark.parametrize(
        ("edition", "enabled"),
        [
            (DeploymentEdition.COMMUNITY, True),
            (DeploymentEdition.ENTERPRISE, False),
            (DeploymentEdition.CLOUD, False),
        ],
    )
    def test_evaluation_edition_required_rejects_unavailable_deployments(
        self, config_overrides: Callable[..., None], edition: DeploymentEdition, enabled: bool
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=edition, ENABLE_EVALUATION=enabled)
        app = Flask(__name__)

        @evaluation_edition_required
        def evaluation_view():
            return "evaluation_success"

        with app.test_request_context(), pytest.raises(HTTPException) as exc_info:
            evaluation_view()

        assert exc_info.value.code == 404


class TestBillingPaidPlanRequired:
    @pytest.mark.parametrize("plan", [CloudPlan.PROFESSIONAL, CloudPlan.TEAM])
    def test_should_allow_paid_plan(self, plan: CloudPlan):
        @cloud_edition_billing_paid_plan_required
        def paid_view():
            return "paid_success"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan", return_value=plan
            ) as get_workspace_plan,
        ):
            result = paid_view()

        assert result == "paid_success"
        get_workspace_plan.assert_called_once_with("tenant123")

    @pytest.mark.parametrize("plan", [CloudPlan.SANDBOX, None])
    def test_should_reject_non_paid_plan(self, plan: CloudPlan | None):
        app = create_app_with_login()

        @cloud_edition_billing_paid_plan_required
        def paid_view():
            return "paid_success"

        with app.test_request_context():
            with (
                patch(
                    "controllers.console.wraps.current_account_with_tenant",
                    return_value=(MockUser("test_user"), "tenant123"),
                ),
                patch("controllers.console.wraps.FeatureService.get_workspace_plan", return_value=plan),
                pytest.raises(HTTPException) as exc_info,
            ):
                paid_view()

        assert exc_info.value.code == 403
        assert "requires a paid plan" in str(exc_info.value.description)

    def test_should_return_service_unavailable_when_billing_lookup_fails(self) -> None:
        app = create_app_with_login()

        @cloud_edition_billing_paid_plan_required
        def paid_view() -> str:
            return "paid_success"

        with app.test_request_context():
            with (
                patch(
                    "controllers.console.wraps.current_account_with_tenant",
                    return_value=(MockUser("test_user"), "tenant123"),
                ),
                patch(
                    "controllers.console.wraps.FeatureService.get_workspace_plan",
                    side_effect=BillingUpstreamUnavailableError("billing unavailable"),
                ),
                pytest.raises(HTTPException) as exc_info,
            ):
                paid_view()

        assert exc_info.value.code == 503
        assert "temporarily unavailable" in str(exc_info.value.description)

    @pytest.mark.parametrize("plan", ["professional", "team"])
    def test_evaluation_guard_allows_cloud_paid_plan(self, config_overrides: Callable[..., None], plan: str) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)

        @evaluation_paid_plan_required
        def evaluation_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=CloudPlan(plan),
            ) as get_workspace_plan,
        ):
            assert evaluation_view() == "allowed"

        get_workspace_plan.assert_called_once_with("tenant123")

    def test_evaluation_guard_rejects_cloud_sandbox(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)

        @evaluation_paid_plan_required
        def evaluation_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=CloudPlan.SANDBOX,
            ),
            pytest.raises(HTTPException) as exc_info,
        ):
            evaluation_view()

        assert exc_info.value.code == 403
        assert isinstance(exc_info.value, PaidPlanRequiredError)
        assert exc_info.value.error_code == "paid_plan_required"

    def test_evaluation_guard_skips_billing_for_enterprise(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.ENTERPRISE, ENABLE_EVALUATION=True)

        @evaluation_paid_plan_required
        def evaluation_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan", side_effect=AssertionError("no billing")
            ),
        ):
            assert evaluation_view() == "allowed"

    def test_evaluation_guard_fails_closed_on_billing_error(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)

        @evaluation_paid_plan_required
        def evaluation_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                side_effect=BillingUpstreamUnavailableError("billing unavailable"),
            ),
            pytest.raises(HTTPException) as exc_info,
        ):
            evaluation_view()

        assert exc_info.value.code == 503

    def test_evaluation_guard_serves_documented_paid_plan_error(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, ENABLE_EVALUATION=True)
        app = Flask(__name__)
        blueprint = Blueprint("evaluation_plan_guard", __name__, url_prefix="/check")
        api = ExternalApi(blueprint)
        namespace = Namespace("evaluation", path="/")

        @namespace.route("/evaluation")
        class EvaluationResource(Resource):
            @evaluation_paid_plan_required
            def get(self) -> dict[str, str]:
                return {"result": "allowed"}

        api.add_namespace(namespace)
        app.register_blueprint(blueprint)

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=CloudPlan.SANDBOX,
            ),
        ):
            response = app.test_client().get("/check/evaluation")

        assert response.status_code == 403
        assert response.json["code"] == "paid_plan_required"

    @pytest.mark.parametrize("guard", [local_plugin_package_paid_plan_required, plugin_debugging_paid_plan_required])
    @pytest.mark.parametrize("plan", [CloudPlan.PROFESSIONAL, CloudPlan.TEAM])
    # spec: plugin-management/cloud-paid-workspace-can-upload-and-install-local-packages
    def test_local_plugin_package_guard_allows_cloud_paid_plan(
        self,
        config_overrides: Callable[..., None],
        guard: Callable[[Callable[[], str]], Callable[[], str]],
        plan: CloudPlan,
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

        @guard
        def protected_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=plan,
            ) as get_workspace_plan,
        ):
            assert protected_view() == "allowed"

        get_workspace_plan.assert_called_once_with("tenant123")

    @pytest.mark.parametrize("guard", [local_plugin_package_paid_plan_required, plugin_debugging_paid_plan_required])
    # spec: plugin-management/cloud-sandbox-cannot-upload-or-install-local-packages
    def test_local_plugin_package_guard_rejects_cloud_sandbox(
        self,
        config_overrides: Callable[..., None],
        guard: Callable[[Callable[[], str]], Callable[[], str]],
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

        @guard
        def protected_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=CloudPlan.SANDBOX,
            ),
            pytest.raises(HTTPException) as exc_info,
        ):
            protected_view()

        assert exc_info.value.code == 403
        assert isinstance(exc_info.value, PaidPlanRequiredError)
        assert exc_info.value.error_code == "paid_plan_required"

    @pytest.mark.parametrize("guard", [local_plugin_package_paid_plan_required, plugin_debugging_paid_plan_required])
    @pytest.mark.parametrize("edition", [DeploymentEdition.COMMUNITY, DeploymentEdition.ENTERPRISE])
    # spec: plugin-management/community-and-enterprise-skip-billing-for-local-packages
    def test_local_plugin_package_guard_skips_billing_outside_cloud(
        self,
        config_overrides: Callable[..., None],
        guard: Callable[[Callable[[], str]], Callable[[], str]],
        edition: DeploymentEdition,
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=edition)

        @guard
        def protected_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                side_effect=AssertionError("billing must not be queried"),
            ),
        ):
            assert protected_view() == "allowed"

    @pytest.mark.parametrize("guard", [local_plugin_package_paid_plan_required, plugin_debugging_paid_plan_required])
    # spec: plugin-management/cloud-billing-outage-fails-closed-for-local-packages
    def test_local_plugin_package_guard_fails_closed_on_billing_error(
        self,
        config_overrides: Callable[..., None],
        guard: Callable[[Callable[[], str]], Callable[[], str]],
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

        @guard
        def protected_view() -> str:
            return "allowed"

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                side_effect=BillingUpstreamUnavailableError("billing unavailable"),
            ),
            pytest.raises(HTTPException) as exc_info,
        ):
            protected_view()

        assert exc_info.value.code == 503

    @pytest.mark.parametrize("guard", [local_plugin_package_paid_plan_required, plugin_debugging_paid_plan_required])
    def test_local_plugin_package_guard_serves_documented_paid_plan_error(
        self,
        config_overrides: Callable[..., None],
        guard: Callable[..., Callable[..., dict[str, str]]],
    ) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        app = Flask(__name__)
        blueprint = Blueprint("local_plugin_plan_guard", __name__, url_prefix="/check")
        api = ExternalApi(blueprint)
        namespace = Namespace("local_plugin", path="/")

        @namespace.route("/upload")
        class LocalPluginUploadResource(Resource):
            @guard
            def post(self) -> dict[str, str]:
                return {"result": "allowed"}

        api.add_namespace(namespace)
        app.register_blueprint(blueprint)

        with (
            patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ),
            patch(
                "controllers.console.wraps.FeatureService.get_workspace_plan",
                return_value=CloudPlan.SANDBOX,
            ),
        ):
            response = app.test_client().post("/check/upload")

        assert response.status_code == 403
        assert response.json["code"] == "paid_plan_required"


class TestBillingResourceLimits:
    """Test billing resource limit decorators"""

    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    def test_should_allow_when_under_resource_limit(self):
        """Test that requests are allowed when under resource limits"""
        # Arrange
        mock_features = MagicMock()
        mock_features.members.limit = 10
        mock_features.members.size = 5

        @cloud_edition_billing_resource_check("members")
        def add_member():
            return "member_added"

        # Act
        with patch(
            "controllers.console.wraps.current_account_with_tenant", return_value=(MockUser("test_user"), "tenant123")
        ):
            with patch(
                "controllers.console.wraps.FeatureService.get_features", return_value=mock_features
            ) as get_features:
                result = add_member()

        # Assert
        assert result == "member_added"
        get_features.assert_called_once_with("tenant123", exclude_vector_space=True)

    def test_should_load_vector_space_from_dedicated_quota_api(self, config_overrides: Callable[..., None]):
        """Test vector-space limit checks avoid loading the full feature payload."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        # Arrange
        mock_vector_space = MagicMock()
        mock_vector_space.limit = 10
        mock_vector_space.size = 5

        @cloud_edition_billing_resource_check("vector_space")
        def add_segment():
            return "segment_added"

        # Act
        with patch(
            "controllers.console.wraps.current_account_with_tenant", return_value=(MockUser("test_user"), "tenant123")
        ):
            with (
                patch(
                    "controllers.console.wraps.FeatureService.get_vector_space", return_value=mock_vector_space
                ) as get_vector_space,
                patch("controllers.console.wraps.FeatureService.get_features") as get_features,
            ):
                result = add_segment()

        # Assert
        assert result == "segment_added"
        get_vector_space.assert_called_once_with("tenant123")
        get_features.assert_not_called()

    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    def test_should_reject_when_over_resource_limit(self):
        """Test that requests are rejected when over resource limits"""
        # Arrange
        app = create_app_with_login()
        mock_features = MagicMock()
        mock_features.members.limit = 10
        mock_features.members.size = 10

        @cloud_edition_billing_resource_check("members")
        def add_member():
            return "member_added"

        # Act & Assert
        with app.test_request_context():
            with patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ):
                with patch("controllers.console.wraps.FeatureService.get_features", return_value=mock_features):
                    with pytest.raises(HTTPException) as exc_info:
                        add_member()
                    assert exc_info.value.code == 403
                    assert "members has reached the limit" in str(exc_info.value.description)

    @config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    def test_should_check_source_for_documents_limit(self):
        """Test document limit checks request source"""
        # Arrange
        app = create_app_with_login()
        mock_features = MagicMock()
        mock_features.documents_upload_quota.limit = 100
        mock_features.documents_upload_quota.size = 100

        @cloud_edition_billing_resource_check("documents")
        def upload_document():
            return "document_uploaded"

        # Test 1: Should reject when source is datasets
        with app.test_request_context("/?source=datasets"):
            with patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ):
                with patch("controllers.console.wraps.FeatureService.get_features", return_value=mock_features):
                    with pytest.raises(HTTPException) as exc_info:
                        upload_document()
                    assert exc_info.value.code == 403

        # Test 2: Should allow when source is not datasets
        with app.test_request_context("/?source=other"):
            with patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ):
                with patch("controllers.console.wraps.FeatureService.get_features", return_value=mock_features):
                    result = upload_document()
                    assert result == "document_uploaded"

        # Test 3: Form source must enforce the same quota as query source
        with app.test_request_context("/", method="POST", data={"source": "datasets"}):
            with patch(
                "controllers.console.wraps.current_account_with_tenant",
                return_value=(MockUser("test_user"), "tenant123"),
            ):
                with patch("controllers.console.wraps.FeatureService.get_features", return_value=mock_features):
                    with pytest.raises(HTTPException) as exc_info:
                        upload_document()
                    assert exc_info.value.code == 403


@dataclass
class InMemorySortedSets:
    """In-memory Redis sorted sets with the operations the knowledge rate limit uses."""

    sets: dict[str | bytes, dict[str | bytes | int | float, float]] = field(default_factory=dict)

    def zadd(self, name: str | bytes, mapping: dict[str | bytes | int | float, float | int | str | bytes]) -> int:
        members = self.sets.setdefault(name, {})
        added = sum(1 for member in mapping if member not in members)
        members.update({member: float(score) for member, score in mapping.items()})
        return added

    def zremrangebyscore(self, name: str | bytes, min: float | str, max: float | str) -> int:
        members = self.sets.get(name, {})
        expired = [member for member, score in members.items() if float(min) <= score <= float(max)]
        for member in expired:
            del members[member]
        return len(expired)

    def zcard(self, name: str | bytes) -> int:
        return len(self.sets.get(name, {}))


def _account_in_tenant(tenant_id: str) -> Account:
    account = make_account()
    tenant = Tenant(name="Test Workspace")
    tenant.id = tenant_id
    account._current_tenant = tenant
    return account


class TestRateLimiting:
    """Test the console knowledge rate limit with real Redis-shaped state and a real SQLite session."""

    @staticmethod
    def _enforcer(redis: InMemorySortedSets, session_maker: sessionmaker[Session]) -> Callable[[str], None]:
        return partial(
            enforce_knowledge_rate_limit,
            redis=redis,
            session_maker=session_maker,
            get_knowledge_rate_limit=lambda _tenant_id: KnowledgeRateLimitModel(
                enabled=True, limit=10, subscription_plan="professional"
            ),
        )

    def test_should_allow_requests_within_rate_limit(self, sqlite_session_factory: sessionmaker[Session]):
        redis = InMemorySortedSets()
        app = create_app_with_login()

        with app.test_request_context():
            g._login_user = _account_in_tenant("tenant123")
            check_knowledge_rate_limit(self._enforcer(redis, sqlite_session_factory))

        assert redis.zcard("rate_limit_tenant123") == 1
        with sqlite_session_factory() as session:
            assert session.scalars(select(RateLimitLog)).all() == []

    def test_should_reject_requests_over_rate_limit(self, sqlite_session_factory: sessionmaker[Session]):
        """Over-limit requests are rejected and logged without committing the request session."""
        now = int(time.time() * 1000)
        redis = InMemorySortedSets(sets={"rate_limit_tenant123": {f"earlier-{i}": float(now - i) for i in range(10)}})
        app = create_app_with_login()

        with sqlite_session_factory() as request_session:
            # Unrelated pending work on the request-scoped session must not be committed by the audit write.
            request_session.add(RateLimitLog(tenant_id="pending", subscription_plan="team", operation="knowledge"))

            with app.test_request_context():
                g._login_user = _account_in_tenant("tenant123")
                with pytest.raises(HTTPException) as exc_info:
                    check_knowledge_rate_limit(self._enforcer(redis, sqlite_session_factory))

            assert exc_info.value.code == 403
            assert "rate limit" in str(exc_info.value.description)

        with sqlite_session_factory() as verify_session:
            rate_limit_logs = verify_session.scalars(select(RateLimitLog)).all()

        assert len(rate_limit_logs) == 1
        assert rate_limit_logs[0].tenant_id == "tenant123"
        assert rate_limit_logs[0].subscription_plan == "professional"
        assert rate_limit_logs[0].operation == "knowledge"


class TestCloudUtmRecord:
    """Test cloud UTM recording decorator."""

    def test_should_record_utm_for_cloud_edition_and_cookie(self, config_overrides: Callable[..., None]):
        """Test Cloud UTM recording without loading tenant features."""
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        app = create_app_with_login()

        @cloud_utm_record
        def view():
            return "success"

        with app.test_request_context("/", headers={"Cookie": "utm_info={}"}):
            with (
                patch("controllers.console.wraps.current_account_with_tenant", return_value=(MockUser("u1"), "t1")),
                patch("controllers.console.wraps.OperationService.record_utm") as record_utm,
                patch("controllers.console.wraps.FeatureService.get_features") as get_features,
            ):
                result = view()

        assert result == "success"
        record_utm.assert_called_once_with("t1", {})
        get_features.assert_not_called()

    def test_should_skip_utm_outside_cloud_edition(self):
        """Test UTM recording skips tenant feature loading outside the Cloud edition."""
        app = create_app_with_login()

        @cloud_utm_record
        def view():
            return "success"

        with app.test_request_context("/", headers={"Cookie": "utm_info={}"}):
            with (
                patch("controllers.console.wraps.current_account_with_tenant") as current_account,
                patch("controllers.console.wraps.OperationService.record_utm") as record_utm,
                patch("controllers.console.wraps.FeatureService.get_features") as get_features,
            ):
                result = view()

        assert result == "success"
        current_account.assert_not_called()
        record_utm.assert_not_called()
        get_features.assert_not_called()


class TestSystemSetup:
    """Test system setup decorator"""

    @staticmethod
    def _complete_setup(session: Session) -> DifySetup:
        setup = DifySetup(version="1.0")
        session.add(setup)
        session.commit()
        return setup

    def test_should_allow_when_setup_complete(self, sqlite_session: Session):
        """Test that requests are allowed when setup is complete"""
        self._complete_setup(sqlite_session)

        @setup_required
        def admin_view():
            return "admin_success"

        # Act
        result = admin_view()

        # Assert
        assert result == "admin_success"

    def test_should_cache_completed_setup(self, sqlite_session: Session):
        """Test that completed setup skips repeated DB reads in this process"""
        setup = self._complete_setup(sqlite_session)

        @setup_required
        def admin_view():
            return "admin_success"

        assert admin_view() == "admin_success"
        sqlite_session.delete(setup)
        sqlite_session.commit()
        assert admin_view() == "admin_success"
        assert sqlite_session.get(DifySetup, "1.0") is None

    def test_should_not_cache_missing_setup(self, sqlite_session: Session):
        """Test that first-time bootstrap completion can be observed later in the same process"""

        @setup_required
        def admin_view():
            return "admin_success"

        with pytest.raises(NotSetupError):
            admin_view()
        self._complete_setup(sqlite_session)
        assert admin_view() == "admin_success"

    def test_should_raise_not_init_validate_error_with_init_password(
        self, sqlite_session: Session, config_overrides: Callable[..., None]
    ):
        """Test NotInitValidateError when INIT_PASSWORD is set but setup not complete"""

        @setup_required
        def admin_view():
            return "admin_success"

        config_overrides(INIT_PASSWORD="some_password")
        with pytest.raises(NotInitValidateError):
            admin_view()

    def test_should_raise_not_setup_error_without_init_password(self, sqlite_session: Session):
        """Test NotSetupError when no INIT_PASSWORD and setup not complete"""

        @setup_required
        def admin_view():
            return "admin_success"

        # Act & Assert
        with pytest.raises(NotSetupError):
            admin_view()

    @staticmethod
    def _request_session(sqlite_session_factory: sessionmaker[Session]) -> scoped_session[Session]:
        """The request-scoped session the wrapped view and later wrappers share."""
        return scoped_session(sqlite_session_factory)

    @pytest.mark.parametrize("complete", [True, False], ids=["complete", "missing"])
    def test_uncached_setup_read_leaves_no_request_transaction(
        self,
        sqlite_session_factory: sessionmaker[Session],
        sqlite_engine: Engine,
        complete: bool,
    ) -> None:
        """The setup read ends before the wrapped view and the later wrappers' external checks."""
        if complete:
            with sqlite_session_factory.begin() as session:
                session.add(DifySetup(version="1.0"))
        registry = self._request_session(sqlite_session_factory)
        opened: list[int] = []
        event.listen(sqlite_engine, "begin", lambda _conn: opened.append(1))
        event.listen(sqlite_engine, "commit", lambda _conn: opened.append(-1))
        event.listen(sqlite_engine, "rollback", lambda _conn: opened.append(-1))
        observed: list[tuple[bool, int]] = []

        @setup_required
        def admin_view() -> str:
            observed.append((registry().in_transaction(), max(0, sum(opened))))
            return "admin_success"

        if complete:
            assert admin_view() == "admin_success"
            assert observed == [(False, 0)]
        else:
            with pytest.raises(NotSetupError):
                admin_view()
        assert not registry().in_transaction()
        assert max(0, sum(opened)) == 0
        registry.remove()

    @pytest.mark.parametrize("write", ["orm_flushed", "core_dml"])
    def test_setup_read_never_touches_a_callers_request_transaction(
        self, sqlite_session_factory: sessionmaker[Session], write: str
    ) -> None:
        """A request transaction already holding another owner's write is left exactly as it was."""
        with sqlite_session_factory.begin() as session:
            session.add(DifySetup(version="1.0"))
        registry = self._request_session(sqlite_session_factory)
        scoped = registry()
        if write == "orm_flushed":
            scoped.add(DifySetup(version="caller-write"))
            scoped.flush()
        else:
            scoped.execute(insert(DifySetup).values(version="caller-write"))

        @setup_required
        def admin_view() -> str:
            return "admin_success"

        assert admin_view() == "admin_success"
        staged = select(DifySetup.version).where(DifySetup.version == "caller-write")
        assert scoped.in_transaction()
        assert scoped.scalar(staged) == "caller-write"
        with sqlite_session_factory() as other:
            assert other.scalar(staged) is None
        scoped.rollback()
        registry.remove()


class TestCloudEditionBillingKnowledgeLimit:
    """Test cloud edition knowledge add_segment plan gate helper and decorator."""

    def test_helper_rejects_cloud_sandbox_for_add_segment(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        app = create_app_with_login()

        with (
            app.test_request_context(),
            patch("controllers.console.wraps.FeatureService.get_workspace_plan", return_value=CloudPlan.SANDBOX),
            pytest.raises(HTTPException) as exc_info,
        ):
            check_cloud_edition_billing_knowledge_limit("add_segment", "tenant-1")

        assert exc_info.value.code == 403
        assert "upgrade to a paid plan" in str(exc_info.value.description)

    def test_helper_allows_paid_plan_and_non_cloud(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        with patch(
            "controllers.console.wraps.FeatureService.get_workspace_plan", return_value=CloudPlan.PROFESSIONAL
        ) as get_plan:
            check_cloud_edition_billing_knowledge_limit("add_segment", "tenant-1")
        get_plan.assert_called_once_with("tenant-1")

        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
        with patch("controllers.console.wraps.FeatureService.get_workspace_plan") as get_plan:
            check_cloud_edition_billing_knowledge_limit("add_segment", "tenant-1")
        get_plan.assert_not_called()

    def test_decorator_delegates_to_shared_limit_check(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
        app = create_app_with_login()

        @cloud_edition_billing_knowledge_limit_check("add_segment")
        def create_segment() -> str:
            return "created"

        with (
            app.test_request_context(),
            patch("controllers.console.wraps.current_account_with_tenant", return_value=(MockUser("u1"), "tenant-1")),
            patch("controllers.console.wraps.FeatureService.get_workspace_plan", return_value=CloudPlan.SANDBOX),
            pytest.raises(HTTPException) as exc_info,
        ):
            create_segment()

        assert exc_info.value.code == 403


class TestEnterpriseLicense:
    """Test enterprise license decorator"""

    def test_should_allow_with_valid_license(self):
        """Test that valid licenses allow access"""

        @enterprise_license_required
        def enterprise_feature():
            return "enterprise_success"

        # Act
        with patch(
            "controllers.console.wraps.SystemFeatureService.get_license_status",
            return_value=LicenseStatus.ACTIVE,
        ):
            result = enterprise_feature()

        # Assert
        assert result == "enterprise_success"

    @pytest.mark.parametrize("invalid_status", [LicenseStatus.INACTIVE, LicenseStatus.EXPIRED, LicenseStatus.LOST])
    def test_should_reject_with_invalid_license(self, invalid_status):
        """Test that invalid licenses raise UnauthorizedAndForceLogout"""

        @enterprise_license_required
        def enterprise_feature():
            return "enterprise_success"

        # Act & Assert
        with patch(
            "controllers.console.wraps.SystemFeatureService.get_license_status",
            return_value=invalid_status,
        ):
            with pytest.raises(UnauthorizedAndForceLogout) as exc_info:
                enterprise_feature()
            assert "license is invalid" in str(exc_info.value)

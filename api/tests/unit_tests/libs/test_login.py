from collections.abc import Callable
from typing import cast
from unittest.mock import MagicMock

import pytest
from flask import Flask, Response, g
from pytest_mock import MockerFixture
from werkzeug.exceptions import Unauthorized

import libs.login as login_module
from extensions.ext_login import DifyLoginManager
from libs.login import current_user
from machinery.errors import ActiveWorkspaceRequiredError
from models.account import Account, Tenant
from models.enums import EndUserType
from models.model import EndUser
from tests.helpers.unit.config_override import apply_config_overrides


@pytest.mark.parametrize("is_account", [True, False])
def test_request_actor_id_resolves_accounts_and_end_users(monkeypatch: pytest.MonkeyPatch, is_account: bool) -> None:
    user = (
        Account(name="Test", email="test@example.com")
        if is_account
        else EndUser(tenant_id="tenant", app_id="app", type=EndUserType.SERVICE_API, session_id="session")
    )
    user.id = "actor"
    monkeypatch.setattr(login_module, "current_user", user)
    assert login_module.current_request_actor_id() == "actor"


def test_request_actor_id_requires_a_signed_in_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(login_module, "current_user", None)
    with pytest.raises(TypeError, match="current_user must be Account or EndUser"):
        login_module.current_request_actor_id()


@pytest.fixture
def protected_view() -> Callable[..., Response | str]:
    """Build a small login-protected view that exercises the decorator logic."""

    @login_module.login_required
    def _protected_view() -> Response | str:
        return "Protected content"

    return _protected_view


class MockUser:
    """Mock user class for testing."""

    def __init__(self, id: str, is_authenticated: bool = True) -> None:
        self.id = id
        self._is_authenticated = is_authenticated

    @property
    def is_authenticated(self) -> bool:
        return self._is_authenticated


class LoginManagerStub:
    def __init__(self, unauthorized_response: Response) -> None:
        self._unauthorized_response = unauthorized_response

    def unauthorized(self) -> Response:
        return self._unauthorized_response


def _login_manager(app: Flask) -> DifyLoginManager:
    return cast(DifyLoginManager, app.__dict__["login_manager"])


def _unauthorized_mock(app: Flask) -> MagicMock:
    return cast(MagicMock, _login_manager(app).unauthorized)


@pytest.fixture
def login_app(mocker: MockerFixture) -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True

    login_manager = DifyLoginManager()
    login_manager.init_app(app)
    mocker.patch.object(
        login_manager,
        "unauthorized",
        name="unauthorized",
        return_value=Response("Unauthorized", status=401, content_type="application/json"),
    )

    @login_manager.user_loader
    def load_user(_user_id: str) -> None:
        return None

    return app


@pytest.fixture(autouse=True)
def reset_login_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, LOGIN_DISABLED=False)


@pytest.fixture
def csrf_check(mocker: MockerFixture) -> MagicMock:
    return mocker.patch.object(login_module, "check_csrf_token")


@pytest.fixture
def resolve_current_user(mocker: MockerFixture) -> Callable[[MockUser | Account | None], MagicMock]:
    def _patch(user: MockUser | Account | None) -> MagicMock:
        return mocker.patch.object(login_module, "_resolve_current_user", return_value=user)

    return _patch


class TestLoginRequired:
    """Test cases for login_required decorator."""

    def test_authenticated_user_can_access_protected_view(
        self,
        login_app: Flask,
        protected_view: Callable[..., Response | str],
        csrf_check: MagicMock,
        resolve_current_user: Callable[[MockUser | Account | None], MagicMock],
    ) -> None:
        """Test that authenticated users can access protected views."""

        mock_user = MockUser("test_user", is_authenticated=True)
        resolve_user = resolve_current_user(mock_user)

        with login_app.test_request_context():
            result = protected_view()
            csrf_check.assert_called_once()
            assert csrf_check.call_args.args[0].method == "GET"
            assert csrf_check.call_args.args[1] == "test_user"

        assert result == "Protected content"
        resolve_user.assert_called_once_with()
        _unauthorized_mock(login_app).assert_not_called()

    @pytest.mark.parametrize(
        ("resolved_user", "description"),
        [
            pytest.param(None, "missing user", id="missing-user"),
            pytest.param(MockUser("test_user", is_authenticated=False), "unauthenticated user", id="unauthenticated"),
        ],
    )
    def test_unauthorized_access_returns_login_manager_response(
        self,
        login_app: Flask,
        protected_view: Callable[..., Response | str],
        csrf_check: MagicMock,
        resolve_current_user: Callable[[MockUser | Account | None], MagicMock],
        resolved_user: MockUser | None,
        description: str,
    ) -> None:
        """Test that missing or unauthenticated users return the manager response."""

        resolve_user = resolve_current_user(resolved_user)

        with login_app.test_request_context():
            result = protected_view()

        assert result is _unauthorized_mock(login_app).return_value, description
        assert isinstance(result, Response)
        assert result.status_code == 401
        resolve_user.assert_called_once_with()
        _unauthorized_mock(login_app).assert_called_once_with()
        csrf_check.assert_not_called()

    def test_unauthorized_access_propagates_response_object(
        self,
        login_app: Flask,
        protected_view: Callable[..., Response | str],
        csrf_check: MagicMock,
        resolve_current_user: Callable[[MockUser | Account | None], MagicMock],
        mocker: MockerFixture,
    ) -> None:
        """Test that unauthorized responses are propagated as Flask Response objects."""
        resolve_user = resolve_current_user(None)
        response = Response("Unauthorized", status=401, content_type="application/json")
        mocker.patch.object(login_module, "_get_login_manager", return_value=LoginManagerStub(response))

        with login_app.test_request_context():
            result = protected_view()

        assert result is response
        assert isinstance(result, Response)
        resolve_user.assert_called_once_with()
        csrf_check.assert_not_called()

    @pytest.mark.parametrize(
        ("method", "login_disabled"),
        [
            pytest.param("OPTIONS", False, id="options"),
            pytest.param("GET", True, id="login-disabled"),
        ],
    )
    def test_bypass_paths_skip_authentication_and_csrf(
        self,
        login_app: Flask,
        protected_view: Callable[..., Response | str],
        csrf_check: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        resolve_current_user: Callable[[MockUser | Account | None], MagicMock],
        method: str,
        login_disabled: bool,
    ) -> None:
        """Test that bypass conditions skip auth lookup, CSRF, and unauthorized handling."""

        resolve_user = resolve_current_user(MockUser("test_user"))
        apply_config_overrides(monkeypatch, LOGIN_DISABLED=login_disabled)

        with login_app.test_request_context(method=method):
            result = protected_view()
        assert result == "Protected content"
        resolve_user.assert_not_called()
        csrf_check.assert_not_called()
        _unauthorized_mock(login_app).assert_not_called()


class TestGetUser:
    """Test cases for _get_user function."""

    def test_get_user_returns_user_from_g(self, login_app: Flask) -> None:
        """Test that _get_user returns user from g._login_user."""
        mock_user = MockUser("test_user")

        with login_app.test_request_context():
            g._login_user = mock_user
            user = login_module._get_user()
            assert user == mock_user
            assert user is not None
            assert user.id == "test_user"

    def test_get_user_loads_user_if_not_in_g(self, login_app: Flask, mocker: MockerFixture) -> None:
        """Test that _get_user loads user if not already in g."""
        mock_user = MockUser("test_user")

        def load_user_from_request_context() -> None:
            g._login_user = mock_user

        load_user = mocker.patch.object(
            _login_manager(login_app),
            "load_user_from_request_context",
            side_effect=load_user_from_request_context,
        )

        with login_app.test_request_context():
            user = login_module._get_user()

        assert user == mock_user
        load_user.assert_called_once_with()

    def test_get_user_returns_none_without_request_context(self) -> None:
        """Test that _get_user returns None outside request context."""
        user = login_module._get_user()
        assert user is None


class TestCurrentUser:
    """Test cases for current_user proxy."""

    def test_current_user_proxy_returns_authenticated_user(self, login_app: Flask, mocker: MockerFixture) -> None:
        """Test that current_user proxy returns authenticated user."""
        mock_user = MockUser("test_user", is_authenticated=True)
        mocker.patch.object(login_module, "_get_user", return_value=mock_user)

        with login_app.test_request_context():
            assert current_user.id == "test_user"
            assert current_user.is_authenticated is True

    def test_current_user_proxy_raises_attribute_error_when_no_user(
        self, login_app: Flask, mocker: MockerFixture
    ) -> None:
        """Test that current_user proxy handles None user."""
        mocker.patch.object(login_module, "_get_user", return_value=None)

        with login_app.test_request_context():
            with pytest.raises(AttributeError):
                _ = current_user.id


class TestCurrentAccountWithTenant:
    """Test cases for current_account_with_tenant helper."""

    def test_returns_account_and_tenant_id(self, mocker: MockerFixture) -> None:
        account = Account(name="Test User", email="test@example.com")
        tenant = Tenant(name="Test Tenant")
        tenant.id = "tenant-123"
        account._current_tenant = tenant
        current_user_proxy = mocker.Mock()
        current_user_proxy._get_current_object.return_value = account
        mocker.patch.object(login_module, "current_user", new=current_user_proxy)

        account_with_tenant = login_module.current_account_with_tenant()

        assert account_with_tenant.account is account
        assert account_with_tenant.tenant_id == "tenant-123"
        current_user_proxy._get_current_object.assert_called_once_with()

    def test_raises_when_current_user_is_not_account(self, mocker: MockerFixture) -> None:
        mocker.patch.object(login_module, "current_user", new=MockUser("test_user"))

        with pytest.raises(ValueError, match="current_user must be an Account instance"):
            login_module.current_account_with_tenant()

    def test_raises_when_account_has_no_tenant(self, mocker: MockerFixture) -> None:
        account = Account(name="Test User", email="test@example.com")
        mocker.patch.object(login_module, "current_user", new=account)

        with pytest.raises(ActiveWorkspaceRequiredError, match="active workspace"):
            login_module.current_account_with_tenant()


class TestCurrentAccountWithTenantOptional:
    """Test cases for optional current account resolution."""

    def test_returns_account_and_tenant_id_for_authenticated_account(self, mocker: MockerFixture) -> None:
        account = Account(name="Test User", email="test@example.com")
        tenant = Tenant(name="Test Tenant")
        tenant.id = "tenant-123"
        account._current_tenant = tenant
        mocker.patch.object(login_module, "_resolve_current_user", return_value=account)

        user, tenant_id = login_module.current_account_with_tenant_optional()

        assert user is account
        assert tenant_id == "tenant-123"

    def test_returns_none_pair_when_request_loader_raises_unauthorized(self, mocker: MockerFixture) -> None:
        mocker.patch.object(login_module, "_resolve_current_user", side_effect=Unauthorized())

        user, tenant_id = login_module.current_account_with_tenant_optional()

        assert user is None
        assert tenant_id is None

    def test_returns_none_pair_when_resolved_user_is_not_account(self, mocker: MockerFixture) -> None:
        mocker.patch.object(login_module, "_resolve_current_user", return_value=MockUser("end-user"))

        user, tenant_id = login_module.current_account_with_tenant_optional()

        assert user is None
        assert tenant_id is None


class TestResolveTenantIdFallback:
    """Test cases for tenant-only fallback helper."""

    def test_returns_provided_tenant_id_without_current_user_lookup(self, mocker: MockerFixture) -> None:
        current_account_with_tenant = mocker.patch.object(login_module, "current_account_with_tenant")

        tenant_id = login_module.resolve_tenant_id_fallback("tenant-123")

        assert tenant_id == "tenant-123"
        current_account_with_tenant.assert_not_called()

    def test_falls_back_to_current_account_tenant(self, mocker: MockerFixture) -> None:
        account = Account(name="Test User", email="test@example.com")
        tenant = Tenant(name="Test Tenant")
        tenant.id = "tenant-123"
        account._current_tenant = tenant
        mocker.patch.object(
            login_module,
            "current_account_with_tenant",
            return_value=login_module.AccountWithTenant(account=account, tenant_id=tenant.id),
        )

        tenant_id = login_module.resolve_tenant_id_fallback()

        assert tenant_id == "tenant-123"

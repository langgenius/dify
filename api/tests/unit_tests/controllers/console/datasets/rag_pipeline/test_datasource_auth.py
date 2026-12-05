"""Exercise the registered Flask routes, including admission, validation, response shapes and callback transport."""

from collections.abc import Callable
from dataclasses import dataclass

import pytest
from flask import Flask
from flask.testing import FlaskClient
from flask_restx import Api

from controllers.common.rbac import RBACPermission, Workspace
from controllers.console import api as console_api
from controllers.console import console_ns
from controllers.console.datasets.rag_pipeline import datasource_auth as routes_module
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from models.account import Account
from services.data_source.entities.provider_auth import (
    DatasourceAuthorization,
    DatasourceCredentialRateLimitedError,
    DatasourceCredentialRejectedError,
    DatasourceCredentialValidationError,
    DatasourceCredentialValidationUnavailableError,
    DatasourceOAuthClientMissingError,
)
from services.plugin.oauth_state import OAuthStateError
from tests.helpers.unit.controllers.knowledge_fs_controller_fakes import FakeComponent, Recorder, narrowed
from tests.helpers.unit.controllers.rbac_introspection import rbac_checks
from tests.helpers.unit.model_factories import make_account


@dataclass
class DataSources:
    auth: FakeComponent


@dataclass
class Services:
    data_sources: DataSources


type Routes = tuple[FlaskClient, dict[str, Recorder], Account]


@pytest.fixture
def routes(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> Routes:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=True, RBAC_ENABLED=False)
    app = Flask(__name__)
    api = Api(app)
    api.error_handlers = console_api.error_handlers.copy()
    api.add_namespace(console_ns, path="/console/api")
    account = make_account(role=TenantAccountRole.EDITOR)
    identity = AccountWithTenant(account=account, tenant_id="workspace")
    monkeypatch.setattr("controllers.console.flask_admission.current_account_with_tenant", lambda: identity)
    monkeypatch.setattr("controllers.console.wraps.current_account_with_tenant", lambda: identity)
    operations = {
        name: Recorder()
        for name in (
            "create_api_key",
            "update",
            "delete",
            "set_default",
            "rename",
            "save_client",
            "remove_client",
            "list_providers",
            "list_credentials",
            "callback",
            "authorize",
        )
    }
    app.extensions["application_services"] = Services(DataSources(FakeComponent(**operations)))
    return app.test_client(), operations, account


_CREDENTIAL = "aaaaaaaa-aaaa-4bbb-8ccc-aaaaaaaaaaaa"
_PROVIDER = "org/plugin/provider"
_AUTH = "/console/api/auth/plugin/datasource"
_OAUTH = f"/console/api/oauth/plugin/{_PROVIDER}/datasource"


@pytest.mark.parametrize(
    ("suffix", "service_method"),
    [("", "create_api_key"), ("/update", "update")],
)
@pytest.mark.parametrize(
    ("make_error", "status", "code", "message"),
    [
        (
            lambda: DatasourceCredentialRejectedError("API key is required"),
            400,
            "data_source_credential_validation_failed",
            "Failed to validate credentials. Check the credentials and try again.",
        ),
        (
            DatasourceCredentialRateLimitedError,
            429,
            "data_source_credential_validation_rate_limited",
            "The provider rate limited credential validation. Try again later.",
        ),
        (
            DatasourceCredentialValidationUnavailableError,
            502,
            "data_source_credential_validation_unavailable",
            "Credential validation is temporarily unavailable. Try again later.",
        ),
    ],
    ids=["rejected", "rate-limited", "unavailable"],
)
def test_credential_validation_error_http_contract(
    routes: Routes,
    monkeypatch: pytest.MonkeyPatch,
    suffix: str,
    service_method: str,
    make_error: Callable[[], DatasourceCredentialValidationError],
    status: int,
    code: str,
    message: str,
) -> None:
    client, operations, _ = routes
    monkeypatch.setattr("controllers.console.flask_admission.get_request_id", lambda: "a1b2c3d4e5")
    operations[service_method].raises = make_error()
    payload: dict[str, object] = {"credentials": {"api_key": "test-credential"}}
    if suffix:
        payload["credential_id"] = _CREDENTIAL
    response = client.post(f"{_AUTH}/{_PROVIDER}{suffix}", json=payload)
    details = {"request_id": "a1b2c3d4e5"}
    if status == 400:
        details["provider_message"] = "API key is required"
    assert response.status_code == status
    assert response.get_json() == {"code": code, "message": message, "status": status, "details": details}


def _i18n(text: str) -> dict[str, str]:
    return {"en_US": text, "zh_Hans": text, "pt_BR": text, "ja_JP": text}


def _provider_config(name: str, type_: str, label: str, *, required: bool = True) -> dict[str, object]:
    return {
        "type": type_,
        "name": name,
        "scope": None,
        "required": required,
        "default": None,
        "options": None,
        "multiple": False,
        "label": _i18n(label),
        "help": None,
        "url": None,
        "placeholder": None,
    }


def _datasource_credential(credential_id: str = "cred-1", *, is_default: bool = True) -> dict[str, object]:
    return {
        "credential": {
            "api_key": "******",
            "workspace": "engineering",
            "database_id": "db-123",
        },
        "type": "api-key",
        "name": "API Key",
        "avatar_url": "https://cdn.example.com/notion.png",
        "id": credential_id,
        "is_default": is_default,
        "can_set_default": True,
    }


def _datasource_auth() -> dict[str, object]:
    return {
        "author": "Dify",
        "provider": "notion",
        "plugin_id": "langgenius/notion_datasource",
        "plugin_unique_identifier": "langgenius/notion_datasource:0.0.1",
        "icon": "icon.svg",
        "name": "notion",
        "label": _i18n("Notion"),
        "description": _i18n("Notion datasource"),
        "credential_schema": [
            _provider_config("api_key", "secret-input", "API key"),
        ],
        "oauth_schema": {
            "client_schema": [
                _provider_config("client_id", "text-input", "Client ID"),
            ],
            "credentials_schema": [
                _provider_config("access_token", "secret-input", "Access token"),
            ],
            "oauth_custom_client_params": {"client_id": "masked-client", "client_secret": "********"},
            "is_oauth_custom_client_enabled": True,
            "is_system_oauth_params_exists": True,
            "redirect_uri": "https://api.example.com/oauth/callback",
        },
        "credentials_list": [_datasource_credential(), _datasource_credential("cred-2", is_default=False)],
    }


@pytest.mark.parametrize(
    ("method", "suffix", "payload", "operation", "status"),
    [
        ("POST", "", {"credentials": {"key": "input"}}, "create_api_key", 200),
        ("POST", "/update", {"credential_id": _CREDENTIAL.upper()}, "update", 201),
        ("POST", "/delete", {"credential_id": _CREDENTIAL.upper()}, "delete", 200),
        ("POST", "/default", {"id": _CREDENTIAL.upper()}, "set_default", 200),
        ("POST", "/update-name", {"credential_id": _CREDENTIAL.upper(), "name": "new"}, "rename", 200),
        ("POST", "/custom-client", {}, "save_client", 200),
        ("POST", "/custom-client", {"client_params": {}}, "save_client", 200),
        ("POST", "/custom-client", {"enable_oauth_custom_client": False}, "save_client", 200),
        ("DELETE", "/custom-client", None, "remove_client", 200),
    ],
)
def test_writes_admit_then_call_one_use_case(
    routes: Routes, method: str, suffix: str, payload: dict[str, object] | None, operation: str, status: int
) -> None:
    client, operations, account = routes
    path = f"{_AUTH}/{_PROVIDER}{suffix}"
    response = client.open(path, method=method, json=payload)
    assert (response.status_code, response.json) == (status, {"result": "success"})
    call = operations[operation].only_call
    context, provider_id, *_ = call.args
    assert isinstance(context, RequestContext)
    assert (context.active_workspace_id, context.account_id, provider_id) == ("workspace", account.id, _PROVIDER)
    if suffix in ("/update", "/delete", "/default", "/update-name"):
        assert call.args[2] == _CREDENTIAL
    if operation == "save_client":
        assert payload is not None
        assert call.args[2:] == (payload.get("client_params"), payload.get("enable_oauth_custom_client"))
    account.role = TenantAccountRole.NORMAL
    assert client.open(path, method=method, json=payload).status_code == 403
    assert len(operations[operation].calls) == 1


@pytest.mark.parametrize(
    ("suffix", "payload"),
    [
        ("", {}),
        ("", {"credentials": {"key": "test"}, "visibility": "only_me"}),
        ("/delete", {}),
        ("/update-name", {"credential_id": _CREDENTIAL.upper(), "name": "x" * 101}),
        ("/default", {}),
    ],
)
def test_invalid_inputs_do_not_call_service(routes: Routes, suffix: str, payload: dict[str, object] | None) -> None:
    client, operations, _ = routes
    assert client.post(f"{_AUTH}/{_PROVIDER}{suffix}", json=payload).status_code == 422
    assert not any(operation.calls for operation in operations.values())


@pytest.mark.parametrize(("suffix", "defaults"), [("list", False), ("default-list", True)])
def test_provider_lists_admit_normal_members(routes: Routes, suffix: str, defaults: bool) -> None:
    client, operations, account = routes
    account.role = TenantAccountRole.NORMAL
    provider = _datasource_auth()
    operations["list_providers"].return_value = [provider]
    response = client.get(f"{_AUTH}/{suffix}")
    assert (response.status_code, response.json) == (200, {"result": [provider]})
    assert operations["list_providers"].only_call.kwargs == {"defaults_only": defaults}
    assert narrowed(operations["list_providers"].only_call.args[0], RequestContext).account_id == account.id


def test_credential_list_requires_edit_access_and_returns_public_contract(routes: Routes) -> None:
    client, operations, account = routes
    operations["list_credentials"].return_value = [_datasource_credential()]
    response = client.get(f"{_AUTH}/{_PROVIDER}")
    assert (response.status_code, response.json) == (200, {"result": [_datasource_credential()]})

    account.role = TenantAccountRole.NORMAL
    assert client.get(f"{_AUTH}/{_PROVIDER}").status_code == 403
    assert len(operations["list_credentials"].calls) == 1


def test_authorization_sets_an_attempt_specific_cookie(routes: Routes) -> None:
    client, operations, _ = routes
    operations["authorize"].return_value = DatasourceAuthorization(
        "https://provider/authorize?state=abc", "nonce", 300, "digest"
    )
    response = client.get(f"{_OAUTH}/get-authorization-url?credential_id={_CREDENTIAL.upper()}&visibility=only_me")
    assert response.json == {"authorization_url": "https://provider/authorize?state=abc"}
    assert operations["authorize"].only_call.kwargs == {"credential_id": _CREDENTIAL, "visibility": "only_me"}
    cookie = response.headers["Set-Cookie"]
    assert all(
        value in cookie
        for value in (
            "datasource_oauth_digest=nonce",
            "HttpOnly",
            "SameSite=Lax",
            "Max-Age=300",
            f"Path={_OAUTH}/callback",
        )
    )


@pytest.mark.parametrize("allowed", [RBACPermission.CREDENTIAL_CREATE, RBACPermission.CREDENTIAL_MANAGE])
def test_authorization_admits_only_the_permission_for_the_requested_operation(
    routes: Routes, allowed: RBACPermission, config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, operations, _ = routes
    config_overrides(RBAC_ENABLED=True)
    monkeypatch.setattr(
        "services.enterprise.rbac_service.RBACService.CheckAccess.check", lambda *_, scene, **_kwargs: scene == allowed
    )
    operations["authorize"].return_value = DatasourceAuthorization("https://provider/authorize", "nonce", 300, "digest")
    for credential_id, required in (
        (None, RBACPermission.CREDENTIAL_CREATE),
        (_CREDENTIAL, RBACPermission.CREDENTIAL_MANAGE),
    ):
        response = client.get(
            f"{_OAUTH}/get-authorization-url", query_string={"credential_id": credential_id} if credential_id else {}
        )
        assert response.status_code == (200 if allowed == required else 403)
    assert operations["authorize"].only_call.kwargs["credential_id"] == (
        None if allowed == RBACPermission.CREDENTIAL_CREATE else _CREDENTIAL
    )


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (OAuthStateError("context_id not found"), 403, "forbidden"),
        (DatasourceOAuthClientMissingError(), 404, "not_found"),
        (OAuthStateError("context_id is invalid"), 403, "forbidden"),
    ],
)
def test_callback_maps_failures_without_login(routes: Routes, error: Exception, status: int, code: str) -> None:
    client, operations, _ = routes
    operations["callback"].raises = error
    response = client.get(f"{_OAUTH}/callback?state=abc&context_id=query")
    assert response.status_code == status
    assert response.get_json()["code"] == code
    assert operations["callback"].only_call.args[1] is None


@pytest.mark.parametrize(
    ("method", "permission"),
    [
        (routes_module.DatasourceAuth.post, RBACPermission.CREDENTIAL_CREATE),
        (routes_module.DatasourceAuth.get, RBACPermission.CREDENTIAL_MANAGE),
        (routes_module.DatasourceAuthDefaultApi.post, RBACPermission.CREDENTIAL_MANAGE),
        (routes_module.DatasourceAuthUpdateApi.post, RBACPermission.CREDENTIAL_MANAGE),
        (routes_module.DatasourceAuthDeleteApi.post, RBACPermission.CREDENTIAL_MANAGE),
        (routes_module.DatasourceAuthOauthCustomClient.post, RBACPermission.CREDENTIAL_MANAGE),
        (routes_module.DatasourceAuthOauthCustomClient.delete, RBACPermission.CREDENTIAL_MANAGE),
        (routes_module.DatasourceUpdateProviderNameApi.post, RBACPermission.CREDENTIAL_MANAGE),
    ],
)
def test_credential_routes_enforce_workspace_rbac(method: Callable[..., object], permission: RBACPermission) -> None:
    [check] = rbac_checks(method)
    assert check.scene is permission
    assert isinstance(check.locator, Workspace)

"""Credential management with detached SQLAlchemy records, real plugin schemas and a local OAuth proxy store."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants import HIDDEN_VALUE
from core.helper import encrypter
from core.plugin.entities.plugin_daemon import (
    PluginDatasourceProviderEntity,
    PluginOAuthAuthorizationUrlResponse,
    PluginOAuthCredentialsResponse,
)
from core.plugin.impl.datasource import PluginDatasourceManager
from core.plugin.impl.exc import PluginDaemonInternalServerError, PluginInvokeError
from core.plugin.impl.oauth import OAuthHandler
from core.rbac.entities import RBACPermission
from enums.account import TenantAccountRole
from enums.credentials import CredentialType, PermissionEnum
from extensions.ext_redis import redis_client
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeRateLimitError
from graphon.model_runtime.errors.validate import CredentialsValidateFailedError
from machinery.context import RequestContext
from models.account import Account, AccountStatus, Tenant, TenantAccountJoin, TenantStatus
from models.oauth import DatasourceOauthParamConfig, DatasourceProvider
from repositories.credentials.query_repository import CredentialQueryRepository
from repositories.data_source.credential_repository import SQLAlchemyDatasourceCredentialRepository
from repositories.workspace.workspace_repository import WorkspaceRepository
from services.credentials.management_access import CredentialManagementAccess
from services.data_source.auth.provider_gateway import (
    DatasourceProxyContexts,
    PluginDatasourceCatalog,
)
from services.data_source.auth.provider_service import DatasourceAuthService
from services.data_source.entities.provider_auth import (
    DatasourceAuthError,
    DatasourceAuthorization,
    DatasourceCredentialRateLimitedError,
    DatasourceCredentialRejectedError,
    DatasourceCredentialValidationError,
    DatasourceCredentialValidationUnavailableError,
    DatasourceOAuthPermissionError,
    DatasourceScope,
)
from services.plugin.oauth_state import OAuthStateError
from tests.helpers.unit.controllers.knowledge_fs_controller_fakes import Recorder, narrowed
from tests.helpers.unit.model_factories import make_account, make_tenant
from tests.helpers.unit.oauth_proxy import ProxyCache

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIEnvironment

CONTEXT = RequestContext("request", None, "actor", "workspace")
SCOPE = DatasourceScope("workspace", "langgenius/notion_datasource", "notion")
PROVIDER = SCOPE.provider_id


@dataclass(frozen=True)
class DataSourceRegistry[T]:
    data_sources: T


@dataclass
class Auth:
    service: DatasourceAuthService
    repo: SQLAlchemyDatasourceCredentialRepository
    sessions: sessionmaker[Session]
    declaration: PluginDatasourceProviderEntity
    fetch_provider: Recorder
    validate: Recorder
    authorize: Recorder
    exchange: Recorder
    cache: ProxyCache

    def credentials(self) -> list[DatasourceProvider]:
        with self.sessions() as session:
            return list(session.scalars(select(DatasourceProvider).order_by(DatasourceProvider.name)))


def _declaration(scope: DatasourceScope) -> PluginDatasourceProviderEntity:
    secret: dict[str, object] = {"name": "key", "type": "secret-input", "label": {"en_US": "Key"}}
    return PluginDatasourceProviderEntity.model_validate(
        {
            "provider": scope.provider,
            "plugin_id": scope.plugin_id,
            "plugin_unique_identifier": f"{scope.plugin_id}:1",
            "declaration": {
                "identity": {
                    "author": "Dify",
                    "name": scope.provider_id,
                    "description": {"en_US": "source"},
                    "label": {"en_US": "Source"},
                    "icon": "icon",
                },
                "provider_type": "online_document",
                "credentials_schema": [secret],
                "oauth_schema": {"client_schema": [secret], "credentials_schema": [secret]},
            },
        }
    )


@pytest.fixture
def auth(sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Auth:
    manager = PluginDatasourceManager()
    declaration = _declaration(SCOPE)
    fetch_provider = Recorder(declaration)
    monkeypatch.setattr(manager, "fetch_datasource_provider", fetch_provider)
    monkeypatch.setattr(
        manager,
        "fetch_installed_datasource_providers",
        lambda _: [declaration, _declaration(DatasourceScope("workspace", "org/other", "other"))],
    )
    validate = Recorder(True)
    monkeypatch.setattr(manager, "validate_provider_credentials", validate)
    oauth = OAuthHandler()
    authorize = Recorder(
        effect=lambda **_: PluginOAuthAuthorizationUrlResponse(authorization_url=f"https://plugin/auth?state={uuid4()}")
    )
    exchange = Recorder(
        PluginOAuthCredentialsResponse(
            credentials={"key": "token"}, metadata={"name": "OAuth", "avatar_url": "image"}, expires_at=123
        )
    )
    monkeypatch.setattr(oauth, "get_authorization_url", authorize)
    monkeypatch.setattr(oauth, "get_credentials_from_raw_request", exchange)
    cache = ProxyCache()
    for method in ("setex", "getdel", "set", "get"):
        monkeypatch.setattr(redis_client, method, getattr(cache, method))
    monkeypatch.setattr(encrypter, "encrypt_token", lambda workspace, value: f"{workspace}.{value}")
    monkeypatch.setattr(encrypter, "decrypt_token", lambda workspace, value: value.removeprefix(f"{workspace}."))
    store = SQLAlchemyDatasourceCredentialRepository(session_factory=sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=CONTEXT.active_workspace_id),
                make_account(account_id=CONTEXT.account_id),
                TenantAccountJoin(
                    tenant_id=CONTEXT.active_workspace_id, account_id=CONTEXT.account_id, role=TenantAccountRole.EDITOR
                ),
            ]
        )
    service = DatasourceAuthService(
        store=store,
        queries=CredentialQueryRepository(session_factory=sqlite_session_factory),
        plugins=PluginDatasourceCatalog(manager, oauth, console_api_url="https://console/dify"),
        contexts=DatasourceProxyContexts(),
        can_authorize_credentials=CredentialManagementAccess(
            WorkspaceRepository(sqlite_session_factory).active_member_role, TenantAccountRole.is_editing_role
        ),
    )
    return Auth(
        service, store, sqlite_session_factory, declaration, fetch_provider, validate, authorize, exchange, cache
    )


def _query(start: DatasourceAuthorization) -> bytes:
    return (urlsplit(start.authorization_url).query + "&code=abc").encode()


def test_api_key_lifecycle_uses_actor_and_owner_scoped_defaults(auth: Auth) -> None:
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "value", "region": "eu"}, None)
    [row] = auth.credentials()
    assert (row.visibility, row.user_id) == (PermissionEnum.ALL_TEAM, None)
    assert (row.name, row.auth_type, row.encrypted_credentials) == (
        "API KEY 1",
        CredentialType.API_KEY,
        {"key": "workspace.value", "region": "eu"},
    )
    auth.service.update(CONTEXT, PROVIDER, row.id, name="renamed", credentials={"key": HIDDEN_VALUE, "region": "uk"})
    dispatch = auth.validate.last_call.kwargs
    assert (dispatch["user_id"], dispatch["tenant_id"], dispatch["plugin_unique_identifier"]) == (
        "actor",
        "workspace",
        f"{SCOPE.plugin_id}:1",
    )
    assert dispatch["credentials"] == {"key": "value", "region": "uk"}
    with pytest.raises(DatasourceAuthError, match="already exists"):
        auth.service.create_api_key(CONTEXT, PROVIDER, {}, "renamed")
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "second"}, "another")
    new, renamed = auth.credentials()
    auth.service.set_default(CONTEXT, PROVIDER, new.id)
    auth.service.set_default(CONTEXT, PROVIDER, renamed.id)
    auth.service.set_default(CONTEXT, PROVIDER, renamed.id)
    assert [item.id for item in auth.credentials() if item.is_default] == [renamed.id]
    with pytest.raises(DatasourceAuthError, match="already exists"):
        auth.service.rename(CONTEXT, PROVIDER, new.id, "renamed")
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.set_default(CONTEXT, "other", renamed.id)
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.delete(CONTEXT, "other", renamed.id)
    assert len(auth.credentials()) == 2
    auth.service.delete(CONTEXT, PROVIDER, new.id)
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.delete(CONTEXT, PROVIDER, new.id)
    [visible] = auth.service.list_credentials(CONTEXT, PROVIDER)
    assert visible["credential"] == {"key": encrypter.obfuscated_token("workspace.value"), "region": "uk"}


def test_custom_client_keeps_disabled_secrets_available_for_edit_but_not_dispatch(
    auth: Auth, monkeypatch: pytest.MonkeyPatch
) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "private"}, True)
    auth.service.save_client(CONTEXT, PROVIDER, {"key": HIDDEN_VALUE}, False)
    with auth.sessions.begin() as session:
        session.add(
            DatasourceOauthParamConfig(
                plugin_id=SCOPE.plugin_id, provider=SCOPE.provider, system_credentials={"system": "client"}
            )
        )
    monkeypatch.setattr("services.data_source.credential_adapters.PluginService.is_plugin_verified", lambda *_: True)
    [default] = auth.service.list_providers(CONTEXT, defaults_only=True)
    assert len(auth.service.list_providers(CONTEXT, defaults_only=False)) == 2
    schema = default["oauth_schema"]
    assert isinstance(schema, dict)
    assert schema["is_oauth_custom_client_enabled"] is False
    assert schema["oauth_custom_client_params"] == {"key": "pr***te"}
    assert schema["is_system_oauth_params_exists"] is True
    auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    assert auth.authorize.last_call.kwargs["system_credentials"] == {"system": "client"}
    auth.service.remove_client(CONTEXT, PROVIDER)
    config = auth.repo.get_oauth_client_config(
        workspace_id=SCOPE.workspace_id, plugin_id=SCOPE.plugin_id, provider=SCOPE.provider
    )
    assert config.encrypted_tenant_params is None
    assert config.system_credentials == {"system": "client"}


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (None, PermissionEnum.ONLY_ME),
        ("partial_members", PermissionEnum.ONLY_ME),
        ("bad", PermissionEnum.ONLY_ME),
        ("all_team_members", PermissionEnum.ALL_TEAM),
    ],
)
def test_oauth_creation_and_reauthorization_preserve_owner_and_visibility(
    auth: Auth,
    requested: str | None,
    expected: PermissionEnum,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    allowed = RBACPermission.CREDENTIAL_CREATE
    config_overrides(RBAC_ENABLED=True)
    monkeypatch.setattr(
        "services.enterprise.rbac_service.RBACService.CheckAccess.check", lambda *_, scene: scene == allowed
    )
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    start = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=requested)
    auth.service.callback(PROVIDER, start.context_id, _query(start))
    [row] = auth.credentials()
    assert (row.user_id, row.visibility, row.name, row.avatar_url, row.expires_at, row.encrypted_credentials) == (
        "actor",
        expected,
        "OAuth",
        "image",
        123,
        {"key": "workspace.token"},
    )
    call = auth.exchange.last_call.kwargs
    assert (call["user_id"], call["plugin_unique_identifier"], call["system_credentials"]) == (
        "actor",
        f"{SCOPE.plugin_id}:1",
        {"key": "client"},
    )
    assert _query(start) in narrowed(call["raw_request"], bytes)
    [own] = auth.service.list_credentials(CONTEXT, PROVIDER)
    assert own["can_set_default"] == (expected == PermissionEnum.ALL_TEAM)
    viewer = CONTEXT._replace(account_id="another")
    assert bool(auth.service.list_credentials(viewer, PROVIDER)) == (expected == PermissionEnum.ALL_TEAM)
    assert bool(auth.service.list_providers(viewer, defaults_only=True)[0]["credentials_list"]) == (
        expected == PermissionEnum.ALL_TEAM
    )
    with pytest.raises(OAuthStateError, match="context_id is invalid"):
        auth.service.callback(PROVIDER, start.context_id, _query(start))
    second = auth.service.authorize(CONTEXT, PROVIDER, credential_id=row.id, visibility="all_team_members")
    auth.exchange.return_value = PluginOAuthCredentialsResponse(
        credentials={"key": "fresh"}, metadata={"name": "other"}, expires_at=999
    )
    allowed = RBACPermission.CREDENTIAL_MANAGE
    auth.service.callback(PROVIDER, second.context_id, _query(second))
    [updated] = auth.credentials()
    assert (updated.id, updated.name, updated.visibility, updated.expires_at, updated.avatar_url) == (
        row.id,
        row.name,
        row.visibility,
        999,
        "image",
    )


def test_unbound_context_and_changed_package_are_rejected(auth: Auth) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    with pytest.raises(OAuthStateError, match="Invalid OAuth attempt"):
        auth.service.callback(PROVIDER, "old", b"state=old")
    start = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    auth.declaration.plugin_unique_identifier = f"{SCOPE.plugin_id}:2"
    with pytest.raises(OAuthStateError, match="Plugin changed"):
        auth.service.callback(PROVIDER, start.context_id, _query(start))
    assert auth.exchange.calls == []


@pytest.mark.parametrize("target", ["api-key", "another-provider"])
def test_reauthorization_requires_an_oauth_credential_for_the_same_provider(auth: Auth, target: str) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    if target == "api-key":
        auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "saved"}, "Original")
    else:
        start = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
        auth.service.callback(PROVIDER, start.context_id, _query(start))
        with auth.sessions.begin() as session:
            row = session.scalars(select(DatasourceProvider)).one()
            row.provider = "other"
    [original] = auth.credentials()
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.authorize(CONTEXT, PROVIDER, credential_id=original.id, visibility=None)
    [after] = auth.credentials()
    assert (after.encrypted_credentials, after.auth_type, after.provider) == (
        original.encrypted_credentials,
        original.auth_type,
        original.provider,
    )


def test_stale_snapshot_cannot_overwrite_credentials(auth: Auth) -> None:
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "old"}, "original")
    [row] = auth.credentials()

    def rotate(**_kwargs: object) -> bool:
        with auth.sessions.begin() as session:
            current = session.get_one(DatasourceProvider, row.id)
            current.encrypted_credentials = {"key": "workspace.rotated"}
        return True

    auth.validate.effect = rotate
    with pytest.raises(DatasourceAuthError, match="changed"):
        auth.service.update(CONTEXT, PROVIDER, row.id, name="other", credentials={"key": HIDDEN_VALUE})
    [actual] = auth.credentials()
    assert (actual.name, actual.encrypted_credentials) == ("original", {"key": "workspace.rotated"})


def test_parallel_browser_callbacks_deliver_only_provider_query_to_the_right_grant(
    auth: Auth, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    """Both tabs share a cookie jar and complete in reverse order against the actual callback adapter."""
    from flask import Flask
    from flask_restx import Api

    from controllers.console.datasets.rag_pipeline.datasource_auth import (
        DatasourceOAuthCallback,
        DatasourcePluginOAuthAuthorizationUrl,
    )
    from enums import DeploymentEdition
    from enums.account import TenantAccountRole
    from libs.login import AccountWithTenant
    from tests.helpers.unit.model_factories import make_account

    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        LOGIN_DISABLED=True,
        RBAC_ENABLED=False,
        CONSOLE_API_URL="https://console/dify",
    )
    app = Flask(__name__)

    @dataclass
    class AuthServices:
        auth: DatasourceAuthService

    app.extensions["application_services"] = DataSourceRegistry(AuthServices(auth.service))
    account = make_account(account_id=CONTEXT.account_id, role=TenantAccountRole.EDITOR)
    identity = AccountWithTenant(account, CONTEXT.active_workspace_id)
    monkeypatch.setattr("controllers.console.flask_admission.current_account_with_tenant", lambda: identity)
    monkeypatch.setattr("controllers.console.wraps.current_account_with_tenant", lambda: identity)
    root = "/console/api/oauth/plugin/<path:provider_id>/datasource"
    api = Api(app)
    api.add_resource(DatasourcePluginOAuthAuthorizationUrl, root + "/get-authorization-url")
    api.add_resource(DatasourceOAuthCallback, root + "/callback")
    internal = app.wsgi_app

    def strip_public_prefix(environ: WSGIEnvironment, start_response: StartResponse) -> Iterable[bytes]:
        assert environ["PATH_INFO"].startswith("/dify/")
        environ["PATH_INFO"] = environ["PATH_INFO"].removeprefix("/dify")
        return internal(environ, start_response)

    monkeypatch.setattr(app, "wsgi_app", strip_public_prefix)
    client = app.test_client()
    client.set_cookie("access_token", "test-session-marker")
    client.set_cookie("refresh_token", "test-refresh-marker")
    path = "/dify" + root.replace("<path:provider_id>", PROVIDER)
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    for _ in range(2):
        start = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
        auth.service.callback(PROVIDER, start.context_id, _query(start))
    attempts = {}
    for row in auth.credentials():
        start_response = client.get(f"{path}/get-authorization-url", query_string={"credential_id": row.id.upper()})
        assert start_response.status_code == 200
        assert f"Path={path}/callback" in start_response.headers["Set-Cookie"]
        assert auth.authorize.last_call.kwargs["redirect_uri"] == f"https://console{path}/callback"
        attempts[row.id] = urlsplit(start_response.get_json()["authorization_url"]).query
    for index, (credential_id, state) in enumerate(reversed(attempts.items())):
        token = f"grant-{index}"
        auth.exchange.return_value = PluginOAuthCredentialsResponse(credentials={"key": token})
        response = client.get(
            f"{path}/callback?code={token}&{state}",
            headers={"Authorization": "Bearer test-header-marker", "X-Private": "test-custom-marker"},
        )
        assert response.status_code == 302
        cookie_name = response.headers["Set-Cookie"].split("=", 1)[0]
        assert client.get_cookie(cookie_name, path=f"{path}/callback") is None
        raw = narrowed(auth.exchange.last_call.kwargs["raw_request"], bytes)
        assert f"code={token}&{state}".encode() in raw
        assert all(
            marker not in raw.lower()
            for marker in (
                b"cookie:",
                b"authorization:",
                b"test-session-marker",
                b"test-refresh-marker",
                b"test-header-marker",
                b"test-custom-marker",
            )
        )
        with auth.sessions() as session:
            assert session.get_one(DatasourceProvider, credential_id).encrypted_credentials == {
                "key": f"workspace.{token}"
            }


def test_wrong_provider_cookie_and_state_cannot_consume_another_attempt(auth: Auth) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    first = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    second = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    for provider, cookie, query in [
        ("other", first.context_id, _query(first)),
        (PROVIDER, second.context_id, _query(first)),
        (PROVIDER, first.context_id, b"state=&state=x"),
        (PROVIDER, first.context_id, b"code=x"),
    ]:
        with pytest.raises(OAuthStateError):
            auth.service.callback(provider, cookie, query)
    assert auth.exchange.calls == []
    auth.service.callback(PROVIDER, second.context_id, _query(second))
    auth.service.callback(PROVIDER, first.context_id, _query(first))
    assert len(auth.credentials()) == 2


def test_authorization_preserves_or_generates_one_unique_state_per_attempt(auth: Auth) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    auth.authorize.effect = None
    for query in ("state=", "state=a&state=b"):
        auth.authorize.return_value = PluginOAuthAuthorizationUrlResponse(
            authorization_url=f"https://plugin/auth?{query}"
        )
        with pytest.raises(OAuthStateError):
            auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    assert not auth.cache.values
    auth.authorize.return_value = PluginOAuthAuthorizationUrlResponse(
        authorization_url="https://plugin/auth?client_id=notion&redirect_uri=preserved%2Fpath"
    )
    attempts = [auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None) for _ in range(2)]
    assert attempts[0].state_digest != attempts[1].state_digest
    for attempt in reversed(attempts):
        assert "?client_id=notion&redirect_uri=preserved%2Fpath&state=" in attempt.authorization_url
        auth.service.callback(PROVIDER, attempt.context_id, _query(attempt))
    auth.authorize.return_value = PluginOAuthAuthorizationUrlResponse(
        authorization_url="https://plugin/auth?state=one-attempt"
    )
    first = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    with pytest.raises(OAuthStateError, match="reused"):
        auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    auth.service.callback(PROVIDER, first.context_id, _query(first))
    assert len(auth.credentials()) == 3


def test_invisible_personal_credentials_cannot_be_mutated(auth: Auth) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    start = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility="only_me")
    auth.service.callback(PROVIDER, start.context_id, _query(start))
    [private] = auth.credentials()
    other = CONTEXT._replace(account_id="another")
    with auth.sessions.begin() as session:
        session.add(make_account(account_id=other.account_id, email="another@example.com"))
        session.add(
            TenantAccountJoin(
                tenant_id=other.active_workspace_id, account_id=other.account_id, role=TenantAccountRole.EDITOR
            )
        )
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.update(other, PROVIDER, private.id, name="changed", credentials={"key": HIDDEN_VALUE})
    assert auth.validate.calls == []
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.rename(other, PROVIDER, private.id, "changed")
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.delete(other, PROVIDER, private.id)
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.set_default(other, PROVIDER, private.id)
    # Visibility can change after authorization, so the callback must recheck inside the write.
    with auth.sessions.begin() as session:
        session.get_one(DatasourceProvider, private.id).visibility = PermissionEnum.ALL_TEAM
    snapshot = auth.repo.get_visible(
        workspace_id=SCOPE.workspace_id,
        plugin_id=SCOPE.plugin_id,
        provider=SCOPE.provider,
        actor_id=other.account_id,
        credential_id=private.id,
    )
    assert snapshot is not None
    pending = auth.service.authorize(other, PROVIDER, credential_id=private.id, visibility=None)
    with auth.sessions.begin() as session:
        session.get_one(DatasourceProvider, private.id).visibility = PermissionEnum.ONLY_ME
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.service.callback(PROVIDER, pending.context_id, _query(pending))
    with pytest.raises(DatasourceAuthError, match="not found"):
        auth.repo.edit(SCOPE, private.id, actor_id=other.account_id, name="changed", encrypted=None, expected=snapshot)
    [unchanged] = auth.credentials()
    assert (unchanged.name, unchanged.user_id, unchanged.encrypted_credentials, unchanged.is_default) == (
        private.name,
        private.user_id,
        private.encrypted_credentials,
        False,
    )


@pytest.fixture(
    params=[
        (
            PluginInvokeError,
            '{"error_type":"ToolProviderCredentialValidationError","message":"API key is required",'
            '"args":{"traceback":"Traceback: /internal/provider.py"}}',
            DatasourceCredentialRejectedError,
            "API key is required",
        ),
        (
            PluginInvokeError,
            '{"error_type":"DatasourceCredentialValidationError","message":"Rejected key secret-key"}',
            DatasourceCredentialRejectedError,
            None,
        ),
        (
            PluginInvokeError,
            '{"error_type":"DatasourceCredentialValidationError","message":"Rejected key nested-secret"}',
            DatasourceCredentialRejectedError,
            None,
        ),
        (
            CredentialsValidateFailedError,
            "Invalid credentials",
            DatasourceCredentialRejectedError,
            "Invalid credentials",
        ),
        (CredentialsValidateFailedError, "   ", DatasourceCredentialRejectedError, None),
        (
            InvokeAuthorizationError,
            "Authorization rejected",
            DatasourceCredentialRejectedError,
            "Authorization rejected",
        ),
        (InvokeRateLimitError, "Internal provider detail", DatasourceCredentialRateLimitedError, None),
        (
            PluginDaemonInternalServerError,
            "Internal daemon detail",
            DatasourceCredentialValidationUnavailableError,
            None,
        ),
        (
            PluginInvokeError,
            '{"error_type":"RuntimeError","message":"429 Too Many Requests"}',
            DatasourceCredentialValidationUnavailableError,
            None,
        ),
        (None, "", DatasourceCredentialValidationUnavailableError, None),
    ],
    ids=[
        "sdk-tool",
        "sdk-datasource",
        "nested-credential",
        "credential",
        "blank-hint",
        "auth",
        "rate-limit",
        "daemon",
        "unknown",
        "false",
    ],
)
def validation_failure(
    request: pytest.FixtureRequest,
) -> tuple[Exception | None, type[DatasourceCredentialValidationError], str | None]:
    error, description, expected, hint = request.param
    return (error(description) if error is not None else None), expected, hint


def test_validation_failure_never_inserts_or_replaces_credentials(
    auth: Auth,
    validation_failure: tuple[Exception | None, type[DatasourceCredentialValidationError], str | None],
) -> None:
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "working"}, "saved")
    [original] = auth.credentials()
    error, expected, hint = validation_failure
    auth.validate.raises = error
    auth.validate.return_value = False
    credentials = {"key": "secret-key", "options": [{"secret": "nested-secret"}]}
    with pytest.raises(expected) as create_error:
        auth.service.create_api_key(CONTEXT, PROVIDER, credentials, "new")
    with pytest.raises(expected) as update_error:
        auth.service.update(CONTEXT, PROVIDER, original.id, name="renamed", credentials=credentials)
    for raised in (create_error.value, update_error.value):
        assert raised.__cause__ is error
        if isinstance(raised, DatasourceCredentialRejectedError):
            assert raised.provider_message == hint
    [after] = auth.credentials()
    assert (after.id, after.name, after.encrypted_credentials) == (
        original.id,
        original.name,
        original.encrypted_credentials,
    )


def test_declaration_lookup_failure_reports_validation_unavailable(auth: Auth) -> None:
    error = PluginDaemonInternalServerError("Plugin daemon is offline")
    auth.fetch_provider.raises = error
    with pytest.raises(DatasourceCredentialValidationUnavailableError) as raised:
        auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "secret-key"}, "new")
    assert raised.value.__cause__ is error
    assert auth.credentials() == []


def test_partial_client_changes_preserve_omitted_fields_and_allow_explicit_clear(auth: Auth) -> None:
    def stored() -> tuple[object, bool]:
        config = auth.repo.get_oauth_client_config(
            workspace_id=SCOPE.workspace_id, provider=SCOPE.provider, plugin_id=SCOPE.plugin_id
        )
        return config.encrypted_tenant_params, config.tenant_enabled

    auth.service.save_client(CONTEXT, PROVIDER, {"key": "original"}, True)
    original, _ = stored()
    auth.service.save_client(CONTEXT, PROVIDER, None, False)
    assert stored() == (original, False)
    auth.service.save_client(CONTEXT, PROVIDER, None, True)
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "updated"}, None)
    assert stored() == ({"key": "workspace.updated"}, True)
    auth.service.save_client(CONTEXT, PROVIDER, {}, None)
    assert stored() == ({}, True)


@pytest.mark.parametrize("case_insensitive", [True, False])
def test_generated_names_follow_the_unique_index_collation(auth: Auth, case_insensitive: bool) -> None:
    from sqlalchemy import text

    if case_insensitive:
        with auth.sessions.begin() as session:
            session.execute(
                text(
                    "CREATE UNIQUE INDEX case_insensitive_provider_name ON datasource_providers "
                    "(tenant_id, plugin_id, provider, name COLLATE NOCASE)"
                )
            )
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "one"}, "api key 1")
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "two"}, "api KEY 2")
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "three"}, None)
    allocated = "API KEY 3" if case_insensitive else "API KEY 1"
    assert {row.name for row in auth.credentials()} == {"api key 1", "api KEY 2", allocated}


def test_shared_credential_can_replace_an_existing_private_default(auth: Auth) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    start = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility="only_me")
    auth.service.callback(PROVIDER, start.context_id, _query(start))
    [private] = auth.credentials()
    with pytest.raises(DatasourceAuthError, match="entire team"):
        auth.service.set_default(CONTEXT, PROVIDER, private.id)
    with auth.sessions.begin() as session:
        session.get_one(DatasourceProvider, private.id).is_default = True
    auth.service.create_api_key(CONTEXT, PROVIDER, {"key": "shared"}, "Team")
    snapshot = next(row for row in auth.credentials() if row.name == "Team")
    auth.service.set_default(CONTEXT._replace(account_id="other"), PROVIDER, snapshot.id)
    assert [row.id for row in auth.credentials() if row.is_default] == [snapshot.id]


@pytest.mark.parametrize("revocation", ["membership", "editing_role", "banned", "closed", "workspace_archived", "rbac"])
@pytest.mark.parametrize("reauthorize", [True, False])
def test_revoked_initiator_cannot_write_team_grants(
    auth: Auth,
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
    revocation: str,
    reauthorize: bool,
) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    first = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility="all_team_members")
    auth.service.callback(PROVIDER, first.context_id, _query(first))
    [original] = auth.credentials()
    attempt = auth.service.authorize(
        CONTEXT, PROVIDER, credential_id=original.id if reauthorize else None, visibility="all_team_members"
    )
    auth.exchange.return_value = PluginOAuthCredentialsResponse(credentials={"key": "replacement"})
    checked = Recorder(False)
    if revocation == "rbac":
        config_overrides(RBAC_ENABLED=True)
        monkeypatch.setattr("services.enterprise.rbac_service.RBACService.CheckAccess.check", checked)
    else:

        def revoke_while_exchanging(**_: object) -> PluginOAuthCredentialsResponse:
            with auth.sessions.begin() as session:
                membership = session.scalars(select(TenantAccountJoin)).one()
                if revocation == "membership":
                    session.delete(membership)
                elif revocation in ("banned", "closed"):
                    session.get_one(Account, membership.account_id).status = AccountStatus(revocation)
                elif revocation == "workspace_archived":
                    session.get_one(Tenant, membership.tenant_id).status = TenantStatus.ARCHIVE
                else:
                    membership.role = TenantAccountRole.NORMAL
            return PluginOAuthCredentialsResponse(credentials={"key": "replacement"})

        auth.exchange.effect = revoke_while_exchanging
    with pytest.raises(DatasourceOAuthPermissionError):
        auth.service.callback(PROVIDER, attempt.context_id, _query(attempt))
    [saved] = auth.credentials()
    assert (saved.id, saved.encrypted_credentials, saved.expires_at) == (
        original.id,
        original.encrypted_credentials,
        original.expires_at,
    )
    if revocation == "rbac":
        assert checked.only_call.args == (CONTEXT.active_workspace_id, CONTEXT.account_id)
        assert checked.only_call.kwargs["scene"] == (
            RBACPermission.CREDENTIAL_MANAGE if reauthorize else RBACPermission.CREDENTIAL_CREATE
        )


def test_oauth_content_edits_require_reauthorization_but_rename_is_allowed(auth: Auth) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    auth.exchange.return_value = PluginOAuthCredentialsResponse(
        credentials={"key": "issued", "refresh_token": "original refresh token"}, expires_at=3600
    )
    attempt = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility=None)
    auth.service.callback(PROVIDER, attempt.context_id, _query(attempt))
    [original] = auth.credentials()
    with pytest.raises(DatasourceAuthError, match="reauthorization"):
        auth.service.update(CONTEXT, PROVIDER, original.id, name="overwrite", credentials={"key": "changed"})
    [unchanged] = auth.credentials()
    assert (unchanged.name, unchanged.encrypted_credentials, unchanged.expires_at) == (
        original.name,
        original.encrypted_credentials,
        original.expires_at,
    )
    auth.service.update(CONTEXT, PROVIDER, original.id, name="new name", credentials=None)
    [saved] = auth.credentials()
    assert (saved.name, saved.encrypted_credentials, saved.expires_at) == (
        "new name",
        original.encrypted_credentials,
        original.expires_at,
    )
    assert auth.validate.calls == []


@pytest.mark.parametrize("reauthorize", [False, True])
def test_empty_oauth_exchange_preserves_grants(auth: Auth, reauthorize: bool) -> None:
    auth.service.save_client(CONTEXT, PROVIDER, {"key": "client"}, True)
    first = auth.service.authorize(CONTEXT, PROVIDER, credential_id=None, visibility="all_team_members")
    auth.service.callback(PROVIDER, first.context_id, _query(first))
    [original] = auth.credentials()
    attempt = auth.service.authorize(
        CONTEXT, PROVIDER, credential_id=original.id if reauthorize else None, visibility=None
    )
    auth.exchange.return_value = PluginOAuthCredentialsResponse(credentials={}, expires_at=999)
    with pytest.raises(DatasourceAuthError, match="empty OAuth credentials"):
        auth.service.callback(PROVIDER, attempt.context_id, _query(attempt))
    [saved] = auth.credentials()
    assert (saved.id, saved.encrypted_credentials, saved.expires_at) == (
        original.id,
        original.encrypted_credentials,
        original.expires_at,
    )

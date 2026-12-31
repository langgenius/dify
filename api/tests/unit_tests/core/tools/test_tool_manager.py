"""Unit tests for ToolManager with persisted providers and isolated external collaborators."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, create_autospec, patch

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from core.app.entities.app_invoke_entities import InvokeFrom
from core.entities.provider_entities import BasicProviderConfig, ProviderConfigType
from core.helper.provider_cache import NoOpProviderCredentialCache
from core.helper.provider_encryption import ProviderConfigEncrypter
from core.plugin.entities.plugin_daemon import CredentialType
from core.plugin.impl.exc import PluginDaemonNotFoundError, PluginNotFoundError
from core.tools.__base.tool_runtime import ToolRuntime
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import (
    ToolEntity,
    ToolIdentity,
    ToolInvokeFrom,
    ToolParameter,
    ToolProviderEntity,
    ToolProviderEntityWithPlugin,
    ToolProviderIdentity,
    ToolProviderType,
)
from core.tools.errors import ToolProviderCredentialValidationError, ToolProviderNotFoundError
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_manager import ToolManager
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from core.tools.workflow_as_tool.tool import WorkflowTool
from graphon.runtime import VariablePool
from models.base import TypeBase
from models.tools import ApiToolProvider, BuiltinToolProvider, WorkflowToolProvider
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.plugin.dispatch_identity import PluginOAuthClientConfig


class _CallableSessionProxy:
    """Lets test code use a session directly while production obtains it from ``db.session()``."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def __call__(self) -> Session:
        return self._session

    def add(self, instance: object) -> None:
        self._session.add(instance)

    def add_all(self, instances: list[object]) -> None:
        self._session.add_all(instances)

    def commit(self) -> None:
        self._session.commit()

    def expire_all(self) -> None:
        self._session.expire_all()

    def get(self, entity: type[object], ident: object) -> object | None:
        return self._session.get(entity, ident)

    def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._session.scalar(statement, *args, **kwargs)

    def scalars(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._session.scalars(statement, *args, **kwargs)

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._session.execute(statement, *args, **kwargs)


@dataclass(frozen=True)
class _ToolDatabase:
    engine: Engine
    session: _CallableSessionProxy


@pytest.fixture
def tool_database(sqlite_engine: Engine) -> Iterator[_ToolDatabase]:
    """Provide isolated provider tables through the same engine/session split used in production."""

    tables = [
        TypeBase.metadata.tables[model.__tablename__]
        for model in (BuiltinToolProvider, ApiToolProvider, WorkflowToolProvider)
    ]
    TypeBase.metadata.create_all(sqlite_engine, tables=tables)
    with Session(sqlite_engine, expire_on_commit=False) as session:
        yield _ToolDatabase(engine=sqlite_engine, session=_CallableSessionProxy(session))


def _builtin_provider(
    *,
    provider_id: str,
    tenant_id: str,
    provider: str = "time",
    name: str = "Time credentials",
    encrypted_credentials: str = '{"encrypted":"value"}',
    is_default: bool = True,
    credential_type: CredentialType = CredentialType.API_KEY,
    expires_at: int = -1,
) -> BuiltinToolProvider:
    record = BuiltinToolProvider(
        tenant_id=tenant_id,
        user_id="00000000-0000-0000-0000-000000000099",
        provider=provider,
        name=name,
        encrypted_credentials=encrypted_credentials,
        is_default=is_default,
        credential_type=credential_type,
        expires_at=expires_at,
    )
    record.id = provider_id
    return record


def _api_provider(
    *, provider_id: str, tenant_id: str, name: str = "api-provider", icon: str = '{"background":"#000","content":"A"}'
) -> ApiToolProvider:
    record = ApiToolProvider(
        name=name,
        icon=icon,
        schema="{}",
        schema_type_str="openapi",
        user_id="00000000-0000-0000-0000-000000000099",
        tenant_id=tenant_id,
        description="desc",
        tools_str="[]",
        credentials_str='{"auth_type":"api_key_query","api_key_value":"secret"}',
        privacy_policy="privacy",
        custom_disclaimer="disclaimer",
    )
    record.id = provider_id
    return record


def _workflow_provider(
    *,
    provider_id: str,
    tenant_id: str,
    name: str = "workflow-provider",
    icon: str = '{"background":"#222","content":"W"}',
) -> WorkflowToolProvider:
    record = WorkflowToolProvider(
        name=name,
        label=name,
        icon=icon,
        app_id=provider_id,
        version="1",
        user_id="00000000-0000-0000-0000-000000000099",
        tenant_id=tenant_id,
        description="desc",
        parameter_configuration="[]",
    )
    record.id = provider_id
    return record


class _SimpleContextVar:
    def __init__(self):
        self._is_set = False
        self._value: Any = None

    def get(self):
        if not self._is_set:
            raise LookupError
        return self._value

    def set(self, value: Any):
        self._value = value
        self._is_set = True


def _setup_list_providers_from_api_mocks(
    monkeypatch,
    *,
    tool_database: _ToolDatabase,
    hardcoded_controller: SimpleNamespace,
    plugin_controller: PluginToolProviderController,
    api_controller: SimpleNamespace,
    workflow_controller: SimpleNamespace,
):
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    monkeypatch.setattr(
        "core.tools.tool_manager.dify_config",
        SimpleNamespace(
            SQLALCHEMY_DATABASE_URI_SCHEME="mysql",
            POSITION_TOOL_INCLUDES_SET=None,
            POSITION_TOOL_EXCLUDES_SET=None,
        ),
    )
    monkeypatch.setattr(
        ToolManager,
        "list_builtin_providers",
        Mock(return_value=[hardcoded_controller, plugin_controller]),
    )
    monkeypatch.setattr(
        ToolManager,
        "list_default_builtin_providers",
        Mock(return_value=[SimpleNamespace(provider="hardcoded")]),
    )
    monkeypatch.setattr("core.tools.tool_manager.is_filtered", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        "core.tools.tool_manager.ToolTransformService.builtin_provider_to_user_provider",
        lambda **kwargs: SimpleNamespace(name=kwargs["provider_controller"].entity.identity.name),
    )
    monkeypatch.setattr(
        "core.tools.tool_manager.ToolTransformService.api_provider_to_controller",
        Mock(side_effect=[api_controller, RuntimeError("invalid")]),
    )
    monkeypatch.setattr(
        "core.tools.tool_manager.ToolTransformService.api_provider_to_user_provider",
        Mock(return_value=SimpleNamespace(name="api-provider")),
    )
    monkeypatch.setattr(
        "core.tools.tool_manager.ToolTransformService.workflow_provider_to_controller",
        Mock(side_effect=[workflow_controller, RuntimeError("deleted app")]),
    )
    monkeypatch.setattr(
        "core.tools.tool_manager.ToolTransformService.workflow_provider_to_user_provider",
        Mock(return_value=SimpleNamespace(name="workflow-provider")),
    )
    monkeypatch.setattr(
        "core.tools.tool_manager.ToolLabelManager.get_tools_labels",
        Mock(
            side_effect=[
                {api_controller.provider_id: ["search"]},
                {workflow_controller.provider_id: ["utility"]},
            ]
        ),
    )
    mock_mcp_service = Mock()
    mock_mcp_service.list_providers.return_value = [SimpleNamespace(name="mcp-provider")]
    monkeypatch.setattr("core.tools.tool_manager.MCPToolManageService", Mock(return_value=mock_mcp_service))
    monkeypatch.setattr("core.tools.tool_manager.BuiltinToolProviderSort.sort", lambda providers: providers)


@pytest.fixture(autouse=True)
def _reset_tool_manager_state():
    from extensions.application_services.tools import resolve_tool_credentials

    old_credential_resolver = ToolManager._credential_resolver
    ToolManager.configure_credential_resolver(resolve_tool_credentials)
    old_hardcoded = ToolManager._hardcoded_providers.copy()
    old_loaded = ToolManager._builtin_providers_loaded
    old_labels = ToolManager._builtin_tools_labels.copy()
    old_external = ToolManager._external_hardcoded_provider_classes
    ToolManager._external_hardcoded_provider_classes = []
    try:
        yield
    finally:
        ToolManager._credential_resolver = old_credential_resolver
        ToolManager._hardcoded_providers = old_hardcoded
        ToolManager._builtin_providers_loaded = old_loaded
        ToolManager._builtin_tools_labels = old_labels
        ToolManager._external_hardcoded_provider_classes = old_external


def test_get_hardcoded_provider_loads_cache_when_empty():
    provider = Mock()
    ToolManager._hardcoded_providers = {}

    def _load():
        ToolManager._hardcoded_providers["weather"] = provider

    with patch.object(ToolManager, "load_hardcoded_providers_cache", side_effect=_load) as mock_load:
        assert ToolManager.get_hardcoded_provider("weather") is provider

    mock_load.assert_called_once()


def test_get_builtin_provider_returns_plugin_for_missing_hardcoded():
    hardcoded = Mock()
    plugin_provider = Mock()
    ToolManager._hardcoded_providers = {"time": hardcoded}

    with patch.object(ToolManager, "get_plugin_provider", return_value=plugin_provider):
        assert ToolManager.get_builtin_provider("time", "tenant-1") is hardcoded
        assert ToolManager.get_builtin_provider("plugin/time", "tenant-1") is plugin_provider


def test_get_plugin_provider_uses_context_cache():
    provider_context = _SimpleContextVar()
    lock_context = _SimpleContextVar()
    lock_context.set(threading.Lock())
    provider_entity = SimpleNamespace(declaration=Mock(), plugin_id="pid", plugin_unique_identifier="uid")

    with patch("core.tools.tool_manager.contexts.plugin_tool_providers", provider_context):
        with patch("core.tools.tool_manager.contexts.plugin_tool_providers_lock", lock_context):
            with patch("core.tools.tool_manager.PluginToolManager") as mock_manager_cls:
                mock_manager_cls.return_value.fetch_tool_provider.return_value = provider_entity
                controller = SimpleNamespace(name="controller")
                with patch("core.tools.tool_manager.PluginToolProviderController", return_value=controller):
                    built = ToolManager.get_plugin_provider("provider-a", "tenant-1")
                    cached = ToolManager.get_plugin_provider("provider-a", "tenant-1")

    assert built is controller
    assert cached is controller
    mock_manager_cls.return_value.fetch_tool_provider.assert_called_once()


def test_get_plugin_provider_raises_when_provider_missing():
    provider_context = _SimpleContextVar()
    lock_context = _SimpleContextVar()
    lock_context.set(threading.Lock())

    with patch("core.tools.tool_manager.contexts.plugin_tool_providers", provider_context):
        with patch("core.tools.tool_manager.contexts.plugin_tool_providers_lock", lock_context):
            with patch("core.tools.tool_manager.PluginToolManager") as mock_manager_cls:
                mock_manager_cls.return_value.fetch_tool_provider.return_value = None
                with pytest.raises(ToolProviderNotFoundError, match="plugin provider provider-a not found"):
                    ToolManager.get_plugin_provider("provider-a", "tenant-1")


@pytest.mark.parametrize(
    "daemon_error",
    [
        # The plugin daemon's typed "plugin not found" — happens when the
        # builtin credential endpoint is hit with a provider name that
        # neither the builtin nor the plugin manager owns.
        PluginNotFoundError("plugin not found"),
        # The lower-level daemon unreachable variant.
        PluginDaemonNotFoundError("daemon not reachable"),
    ],
)
def test_get_plugin_provider_translates_plugin_not_found_to_domain_error(daemon_error):
    """#41805: ``ToolManager.get_builtin_provider`` falls back to
    ``PluginToolManager.fetch_tool_provider``. The pre-fix code let the
    plugin daemon's ``PluginNotFoundError`` bubble up to the console API
    generic exception handler as a 500. Translate it to
    ``ToolProviderNotFoundError`` at this boundary so the API returns a
    controlled 4xx, consistent with the missing-provider path the
    existing ``test_get_plugin_provider_raises_when_provider_missing``
    test already covers.
    """
    provider_context = _SimpleContextVar()
    lock_context = _SimpleContextVar()
    lock_context.set(threading.Lock())

    with patch("core.tools.tool_manager.contexts.plugin_tool_providers", provider_context):
        with patch("core.tools.tool_manager.contexts.plugin_tool_providers_lock", lock_context):
            with patch("core.tools.tool_manager.PluginToolManager") as mock_manager_cls:
                mock_manager_cls.return_value.fetch_tool_provider.side_effect = daemon_error
                with pytest.raises(ToolProviderNotFoundError, match="plugin provider provider-a not found"):
                    ToolManager.get_plugin_provider("provider-a", "tenant-1")


def test_get_tool_runtime_builtin_without_credentials():
    tool = Mock()
    tool.fork_tool_runtime.return_value = "runtime-tool"
    controller = SimpleNamespace(get_tool=Mock(return_value=tool), need_credentials=False)

    with patch.object(ToolManager, "get_builtin_provider", return_value=controller):
        result = ToolManager.get_tool_runtime(
            provider_type=ToolProviderType.BUILT_IN,
            provider_id="time",
            tool_name="current_time",
            tenant_id="tenant-1",
        )

    assert result == "runtime-tool"
    runtime = tool.fork_tool_runtime.call_args.kwargs["runtime"]
    assert runtime.tenant_id == "tenant-1"
    assert runtime.credentials == {}


def test_get_tool_runtime_builtin_missing_tool_raises():
    controller = SimpleNamespace(get_tool=Mock(return_value=None), need_credentials=False)

    with patch.object(ToolManager, "get_builtin_provider", return_value=controller):
        with pytest.raises(ToolProviderNotFoundError, match="builtin tool missing not found"):
            ToolManager.get_tool_runtime(
                provider_type=ToolProviderType.BUILT_IN,
                provider_id="time",
                tool_name="missing",
                tenant_id="tenant-1",
            )


def test_get_tool_runtime_builtin_with_credentials_decrypts_and_forks(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    tool = Mock()
    tool.fork_tool_runtime.return_value = "runtime-tool"
    controller = SimpleNamespace(
        get_tool=Mock(return_value=tool),
        need_credentials=True,
        get_credentials_schema_by_type=Mock(return_value=[]),
    )
    tenant_id = "00000000-0000-0000-0000-000000000001"
    builtin_provider = _builtin_provider(
        provider_id="00000000-0000-0000-0000-000000000002",
        tenant_id=tenant_id,
    )
    tool_database.session.add(builtin_provider)
    tool_database.session.commit()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)

    with patch.object(ToolManager, "get_builtin_provider", return_value=controller):
        with patch("core.helper.credential_utils.check_credential_policy_compliance"):
            encrypter = Mock()
            encrypter.decrypt.return_value = {"api_key": "secret"}
            cache = Mock()
            with patch(
                "services.credentials.tool_runtime_adapters.create_provider_encrypter", return_value=(encrypter, cache)
            ):
                result = ToolManager.get_tool_runtime(
                    provider_type=ToolProviderType.BUILT_IN,
                    provider_id="time",
                    tool_name="weekday",
                    tenant_id=tenant_id,
                )

    assert result == "runtime-tool"
    runtime = tool.fork_tool_runtime.call_args.kwargs["runtime"]
    assert runtime.credentials == {"api_key": "secret"}
    assert runtime.credential_type == CredentialType.API_KEY
    assert runtime.credential_id == builtin_provider.id


@patch("services.credentials.tool_runtime_adapters.create_provider_encrypter")
@patch("services.credentials.tool_runtime_adapters.OAuthHandler")
@patch(
    "services.tools.builtin_tools_manage_service.BuiltinToolManageService.get_oauth_client",
    return_value=PluginOAuthClientConfig("langgenius/time:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", {"client_id": "id"}),
)
@patch("services.credentials.tool_runtime.time.time", return_value=1000)
@patch("core.helper.credential_utils.check_credential_policy_compliance")
@pytest.mark.parametrize("client_credentials", [None, {}, {"client_id": "id"}])
@pytest.mark.parametrize("credential_selection", ["builtin", "plugin-explicit", "plugin-default"])
def test_get_tool_runtime_builtin_refreshes_expired_oauth_credentials(
    mock_check,
    mock_time,
    mock_get_oauth_client,
    mock_oauth_handler_cls,
    mock_create_provider_encrypter,
    monkeypatch: pytest.MonkeyPatch,
    tool_database: _ToolDatabase,
    client_credentials: dict[str, str] | None,
    credential_selection: str,
):
    tool = Mock()
    tool.fork_tool_runtime.return_value = "runtime-tool"
    controller = SimpleNamespace(
        get_tool=Mock(return_value=tool),
        need_credentials=True,
        get_credentials_schema_by_type=Mock(return_value=[]),
    )
    tenant_id = "00000000-0000-0000-0000-000000000001"
    identifier = "langgenius/time:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    mock_get_oauth_client.return_value = (
        PluginOAuthClientConfig(identifier, client_credentials) if client_credentials is not None else None
    )
    plugin_provider = credential_selection != "builtin"
    if plugin_provider:
        controller = PluginToolProviderController(
            entity=ToolProviderEntityWithPlugin.model_validate(
                {
                    "identity": {
                        "author": "langgenius",
                        "name": "time",
                        "description": {"en_US": "Time"},
                        "icon": "icon.svg",
                        "label": {"en_US": "Time"},
                    },
                    "credentials_schema": [{"name": "api_key", "type": "secret-input", "label": {"en_US": "API key"}}],
                }
            ),
            plugin_id="langgenius/time",
            plugin_unique_identifier=identifier,
            tenant_id=tenant_id,
        )
        monkeypatch.setattr(controller, "get_tool", lambda _tool_name: tool)
    provider_id = "00000000-0000-0000-0000-000000000002"
    builtin_provider = _builtin_provider(
        provider_id=provider_id,
        tenant_id=tenant_id,
        credential_type=CredentialType.OAUTH2,
        expires_at=1,
    )
    refreshed = SimpleNamespace(credentials={"token": "new"}, expires_at=123456)

    tool_database.session.add(builtin_provider)
    tool_database.session.commit()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    encrypter = Mock()
    encrypter.decrypt.return_value = {"token": "old"}
    encrypter.encrypt.return_value = {"token": "encrypted"}
    cache = Mock()
    mock_create_provider_encrypter.return_value = (encrypter, cache)
    mock_oauth_handler_cls.return_value.refresh_credentials.return_value = refreshed

    with patch.object(ToolManager, "get_builtin_provider", return_value=controller):
        result = ToolManager.get_tool_runtime(
            provider_type=ToolProviderType.BUILT_IN,
            provider_id="time",
            tool_name="weekday",
            tenant_id=tenant_id,
            credential_id=provider_id if credential_selection == "plugin-explicit" else None,
        )

    assert result == "runtime-tool"
    tool_database.session.expire_all()
    assert tool.fork_tool_runtime.call_args.kwargs["runtime"].credential_id == provider_id
    persisted = tool_database.session.get(BuiltinToolProvider, provider_id)
    assert persisted is not None
    assert persisted.expires_at == refreshed.expires_at
    assert persisted.encrypted_credentials == json.dumps({"token": "encrypted"})
    refresh = mock_oauth_handler_cls.return_value.refresh_credentials
    refresh.assert_called_once()
    assert refresh.call_args.kwargs["user_id"] == builtin_provider.user_id
    assert refresh.call_args.kwargs["system_credentials"] == (client_credentials or {})
    expected_identifier = identifier if plugin_provider or client_credentials is not None else None
    assert refresh.call_args.kwargs["plugin_unique_identifier"] == expected_identifier


def test_get_tool_runtime_builtin_maps_oauth_refresh_failure_to_credential_error(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    tool = Mock()
    controller = SimpleNamespace(
        get_tool=Mock(return_value=tool),
        need_credentials=True,
        get_credentials_schema_by_type=Mock(return_value=[]),
    )
    tenant_id = "00000000-0000-0000-0000-000000000001"
    builtin_provider = _builtin_provider(
        provider_id="00000000-0000-0000-0000-000000000002",
        tenant_id=tenant_id,
        credential_type=CredentialType.OAUTH2,
        expires_at=1,
    )
    tool_database.session.add(builtin_provider)
    tool_database.session.commit()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)

    encrypter = Mock()
    encrypter.decrypt.return_value = {"token": "expired"}
    with (
        patch.object(ToolManager, "get_builtin_provider", return_value=controller),
        patch("services.credentials.tool_runtime_adapters.create_provider_encrypter", return_value=(encrypter, Mock())),
        patch("services.credentials.tool_runtime.time.time", return_value=1000),
        patch(
            "services.tools.builtin_tools_manage_service.BuiltinToolManageService.get_oauth_client",
            return_value=PluginOAuthClientConfig(
                "langgenius/time:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", {"client_id": "id"}
            ),
        ),
        patch("services.credentials.tool_runtime_adapters.OAuthHandler") as oauth_handler_cls,
    ):
        oauth_handler_cls.return_value.refresh_credentials.side_effect = ValueError("refresh token revoked")
        with pytest.raises(ToolProviderCredentialValidationError, match="could not be refreshed"):
            ToolManager.get_tool_runtime(
                provider_type=ToolProviderType.BUILT_IN,
                provider_id="time",
                tool_name="weekday",
                tenant_id=tenant_id,
            )


def _plugin_controller_for_credential_test(plugin_name: str, tool_name: str) -> PluginToolProviderController:
    """Build a credential-requiring plugin controller containing the named tool."""
    tenant_id = "00000000-0000-0000-0000-000000000001"
    return PluginToolProviderController(
        entity=ToolProviderEntityWithPlugin.model_validate(
            {
                "identity": {
                    "author": "langgenius",
                    "name": plugin_name,
                    "description": {"en_US": plugin_name},
                    "icon": "icon.svg",
                    "label": {"en_US": plugin_name},
                },
                "credentials_schema": [{"name": "api_key", "type": "secret-input", "label": {"en_US": "API key"}}],
                "tools": [
                    {
                        "identity": {
                            "author": "langgenius",
                            "name": tool_name,
                            "label": {"en_US": tool_name},
                            "provider": plugin_name,
                        }
                    }
                ],
            }
        ),
        plugin_id=f"langgenius/{plugin_name}",
        plugin_unique_identifier=f"langgenius/{plugin_name}:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        tenant_id=tenant_id,
    )


def _plugin_controller(
    name: str = "plugin-provider",
    *,
    icon: str = "plugin.svg",
    tenant_id: str = "tenant-1",
) -> PluginToolProviderController:
    """Build a minimal real plugin provider controller."""
    return PluginToolProviderController(
        entity=ToolProviderEntityWithPlugin.model_validate(
            {
                "identity": {
                    "author": "langgenius",
                    "name": name,
                    "description": {"en_US": name},
                    "icon": icon,
                    "label": {"en_US": name},
                },
                "tools": [],
            }
        ),
        plugin_id=f"langgenius/{name}",
        plugin_unique_identifier=f"langgenius/{name}:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        tenant_id=tenant_id,
    )


def test_get_tool_runtime_builtin_plugin_credential_deleted_raises(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    plugin_controller = _plugin_controller_for_credential_test("time", "weekday")

    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    with patch.object(ToolManager, "get_builtin_provider", return_value=plugin_controller):
        with pytest.raises(ToolProviderCredentialValidationError, match="credential .* has been deleted"):
            ToolManager.get_tool_runtime(
                provider_type=ToolProviderType.BUILT_IN,
                provider_id="time",
                tool_name="weekday",
                tenant_id="00000000-0000-0000-0000-000000000001",
                credential_id="00000000-0000-0000-0000-000000000002",
            )


def test_get_tool_runtime_builtin_plugin_without_workspace_credential_raises(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    plugin_controller = _plugin_controller_for_credential_test("dify-gmail", "send_draft")

    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    with patch.object(ToolManager, "get_builtin_provider", return_value=plugin_controller):
        with pytest.raises(ToolProviderCredentialValidationError, match="No workspace credential is configured"):
            ToolManager.get_tool_runtime(
                provider_type=ToolProviderType.BUILT_IN,
                provider_id="langgenius/dify-gmail/dify-gmail",
                tool_name="send_draft",
                tenant_id="00000000-0000-0000-0000-000000000001",
            )


def test_get_tool_runtime_hardcoded_provider_without_credential_raises(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    controller = SimpleNamespace(
        get_tool=Mock(return_value=Mock()),
        need_credentials=True,
    )

    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    with patch.object(ToolManager, "get_builtin_provider", return_value=controller):
        with pytest.raises(ToolProviderCredentialValidationError, match="No credential is configured"):
            ToolManager.get_tool_runtime(
                provider_type=ToolProviderType.BUILT_IN,
                provider_id="legacy-provider",
                tool_name="legacy-tool",
                tenant_id="00000000-0000-0000-0000-000000000001",
            )


def test_get_tool_runtime_api_path():
    api_tool = Mock()
    api_tool.fork_tool_runtime.return_value = "api-runtime"
    api_provider = Mock()
    api_provider.get_tool.return_value = api_tool

    with patch.object(ToolManager, "get_api_provider_controller", return_value=(api_provider, {"c": "enc"})):
        encrypter = Mock()
        encrypter.decrypt.return_value = {"c": "dec"}
        with patch("core.tools.tool_manager.create_tool_provider_encrypter", return_value=(encrypter, Mock())):
            assert (
                ToolManager.get_tool_runtime(
                    provider_type=ToolProviderType.API,
                    provider_id="api-1",
                    tool_name="search",
                    tenant_id="tenant-1",
                )
                == "api-runtime"
            )


def test_get_tool_runtime_workflow_path(monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase):
    tenant_id = "00000000-0000-0000-0000-000000000001"
    provider_id = "00000000-0000-0000-0000-000000000002"
    workflow_provider = _workflow_provider(provider_id=provider_id, tenant_id=tenant_id)
    tool_database.session.add(workflow_provider)
    tool_database.session.commit()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    workflow_tool = WorkflowTool(
        workflow_app_id=workflow_provider.app_id,
        workflow_as_tool_id=provider_id,
        version=workflow_provider.version,
        workflow_id="00000000-0000-0000-0000-000000000003",
        workflow_call_depth=0,
        entity=ToolEntity(
            identity=ToolIdentity(author="test", name="wf", label=I18nObject(en_US="Workflow"), provider=provider_id),
        ),
        runtime=ToolRuntime(tenant_id=tenant_id),
        knowledge_retrieval=None,
    )
    workflow_controller = WorkflowToolProviderController(
        entity=ToolProviderEntity(
            identity=ToolProviderIdentity(
                author="test",
                name=workflow_provider.name,
                label=I18nObject(en_US=workflow_provider.label),
                description=I18nObject(en_US=workflow_provider.description),
                icon=workflow_provider.icon,
            ),
        ),
        provider_id=provider_id,
    )
    workflow_controller.tools = [workflow_tool]
    with patch(
        "core.tools.tool_manager.ToolTransformService.workflow_provider_to_controller",
        return_value=workflow_controller,
    ):
        knowledge_retrieval = create_autospec(KnowledgeRetriever, instance=True, spec_set=True)
        runtime_tool = ToolManager.get_tool_runtime(
            provider_type=ToolProviderType.WORKFLOW,
            provider_id=provider_id,
            tool_name="wf",
            tenant_id=tenant_id,
            knowledge_retrieval=knowledge_retrieval,
        )
    assert isinstance(runtime_tool, WorkflowTool)
    assert runtime_tool is not workflow_tool
    assert runtime_tool.entity == workflow_tool.entity
    assert runtime_tool.workflow_as_tool_id == provider_id
    assert runtime_tool.runtime == ToolRuntime(
        tenant_id=tenant_id,
        invoke_from=InvokeFrom.DEBUGGER,
        tool_invoke_from=ToolInvokeFrom.AGENT,
    )
    assert runtime_tool.execution_driver is None
    assert runtime_tool._knowledge_retrieval is knowledge_retrieval
    assert "knowledge_retrieval" not in ToolRuntime.model_fields


def test_get_tool_runtime_plugin_path():
    with patch.object(
        ToolManager,
        "get_plugin_provider",
        return_value=SimpleNamespace(get_tool=lambda _: "plugin-tool"),
    ):
        assert (
            ToolManager.get_tool_runtime(
                provider_type=ToolProviderType.PLUGIN,
                provider_id="plugin-1",
                tool_name="p",
                tenant_id="tenant-1",
            )
            == "plugin-tool"
        )


def test_get_tool_runtime_mcp_path():
    with patch.object(
        ToolManager,
        "get_mcp_provider_controller",
        return_value=SimpleNamespace(get_tool=lambda _: "mcp-tool"),
    ):
        assert (
            ToolManager.get_tool_runtime(
                provider_type=ToolProviderType.MCP,
                provider_id="mcp-1",
                tool_name="m",
                tenant_id="tenant-1",
            )
            == "mcp-tool"
        )


def test_get_tool_runtime_app_not_implemented():
    with pytest.raises(NotImplementedError, match="app provider not implemented"):
        ToolManager.get_tool_runtime(
            provider_type=ToolProviderType.APP,
            provider_id="app",
            tool_name="x",
            tenant_id="tenant-1",
        )


def test_get_agent_runtime_apply_runtime_parameters():
    parameter = ToolParameter.get_simple_instance(
        name="query",
        llm_description="query",
        typ=ToolParameter.ToolParameterType.STRING,
        required=False,
    )
    parameter.form = ToolParameter.ToolParameterForm.FORM

    tool_runtime = SimpleNamespace(runtime=ToolRuntime(tenant_id="tenant-1", runtime_parameters={}))
    tool_runtime.get_merged_runtime_parameters = Mock(return_value=[parameter])

    with patch.object(ToolManager, "get_tool_runtime", return_value=tool_runtime) as mock_get_tool_runtime:
        with patch.object(ToolManager, "_convert_tool_parameters_type", return_value={"query": "hello"}):
            manager = Mock()
            manager.decrypt_tool_parameters.return_value = {"query": "decrypted"}
            with patch("core.tools.tool_manager.ToolParameterConfigurationManager", return_value=manager):
                agent_tool = SimpleNamespace(
                    provider_type=ToolProviderType.API,
                    provider_id="api-1",
                    tool_name="search",
                    tool_parameters={"query": "hello"},
                    credential_id=None,
                )
                result = ToolManager.get_agent_tool_runtime(
                    tenant_id="tenant-1",
                    app_id="app-1",
                    agent_tool=agent_tool,
                    user_id="user-1",
                    invoke_from=InvokeFrom.DEBUGGER,
                    variable_pool=None,
                )

    assert result is tool_runtime
    assert tool_runtime.runtime.runtime_parameters["query"] == "decrypted"
    mock_get_tool_runtime.assert_called_once_with(
        provider_type=ToolProviderType.API,
        provider_id="api-1",
        tool_name="search",
        tenant_id="tenant-1",
        user_id="user-1",
        invoke_from=InvokeFrom.DEBUGGER,
        tool_invoke_from=ToolInvokeFrom.AGENT,
        credential_id=None,
        execution_driver=None,
        knowledge_retrieval=None,
    )


def test_get_workflow_runtime_apply_runtime_parameters():
    parameter = ToolParameter.get_simple_instance(
        name="query",
        llm_description="query",
        typ=ToolParameter.ToolParameterType.STRING,
        required=False,
    )
    parameter.form = ToolParameter.ToolParameterForm.FORM

    workflow_tool = SimpleNamespace(
        provider_type=ToolProviderType.API,
        provider_id="api-1",
        tool_name="search",
        tool_configurations={"query": "hello"},
        credential_id=None,
    )
    tool_runtime2 = SimpleNamespace(runtime=ToolRuntime(tenant_id="tenant-1", runtime_parameters={}))
    tool_runtime2.get_merged_runtime_parameters = Mock(return_value=[parameter])
    knowledge_retrieval = create_autospec(KnowledgeRetriever, instance=True, spec_set=True)
    with patch.object(ToolManager, "get_tool_runtime", return_value=tool_runtime2) as mock_get_tool_runtime:
        with patch.object(ToolManager, "_convert_tool_parameters_type", return_value={"query": "workflow"}):
            manager = Mock()
            manager.decrypt_tool_parameters.return_value = {"query": "workflow-dec"}
            with patch("core.tools.tool_manager.ToolParameterConfigurationManager", return_value=manager):
                workflow_result = ToolManager.get_workflow_tool_runtime(
                    tenant_id="tenant-1",
                    app_id="app-1",
                    node_id="node-1",
                    workflow_tool=workflow_tool,
                    user_id="user-1",
                    invoke_from=InvokeFrom.DEBUGGER,
                    variable_pool=None,
                    knowledge_retrieval=knowledge_retrieval,
                )

    assert workflow_result is tool_runtime2
    assert tool_runtime2.runtime.runtime_parameters["query"] == "workflow-dec"
    mock_get_tool_runtime.assert_called_once_with(
        provider_type=ToolProviderType.API,
        provider_id="api-1",
        tool_name="search",
        tenant_id="tenant-1",
        user_id="user-1",
        invoke_from=InvokeFrom.DEBUGGER,
        tool_invoke_from=ToolInvokeFrom.WORKFLOW,
        credential_id=None,
        execution_driver=None,
        knowledge_retrieval=knowledge_retrieval,
    )


def test_get_agent_runtime_raises_when_runtime_missing():
    tool_runtime = SimpleNamespace(runtime=None, get_merged_runtime_parameters=lambda: [])
    agent_tool = SimpleNamespace(
        provider_type=ToolProviderType.API,
        provider_id="api-1",
        tool_name="search",
        tool_parameters={},
        credential_id=None,
    )
    with patch.object(ToolManager, "get_tool_runtime", return_value=tool_runtime):
        with patch.object(ToolManager, "_convert_tool_parameters_type", return_value={}):
            with patch("core.tools.tool_manager.ToolParameterConfigurationManager", return_value=Mock()):
                with pytest.raises(ValueError, match="runtime not found"):
                    ToolManager.get_agent_tool_runtime(
                        tenant_id="tenant-1",
                        app_id="app-1",
                        agent_tool=agent_tool,
                    )


def test_get_tool_runtime_from_plugin_only_uses_form_parameters():
    form_param = ToolParameter.get_simple_instance(
        name="q",
        llm_description="query",
        typ=ToolParameter.ToolParameterType.STRING,
        required=False,
    )
    form_param.form = ToolParameter.ToolParameterForm.FORM
    llm_param = ToolParameter.get_simple_instance(
        name="llm",
        llm_description="llm",
        typ=ToolParameter.ToolParameterType.STRING,
        required=False,
    )
    llm_param.form = ToolParameter.ToolParameterForm.LLM

    tool_entity = SimpleNamespace(runtime=ToolRuntime(tenant_id="tenant-1", runtime_parameters={}))
    tool_entity.get_merged_runtime_parameters = Mock(return_value=[form_param, llm_param])
    knowledge_retrieval = create_autospec(KnowledgeRetriever, instance=True, spec_set=True)

    with patch.object(ToolManager, "get_tool_runtime", return_value=tool_entity) as mock_get_tool_runtime:
        result = ToolManager.get_tool_runtime_from_plugin(
            tool_type=ToolProviderType.API,
            tenant_id="tenant-1",
            provider="api-1",
            tool_name="search",
            tool_parameters={"q": "hello", "llm": "ignore"},
            user_id="user-1",
            knowledge_retrieval=knowledge_retrieval,
        )

    assert result is tool_entity
    assert tool_entity.runtime.runtime_parameters == {"q": "hello"}
    mock_get_tool_runtime.assert_called_once_with(
        provider_type=ToolProviderType.API,
        provider_id="api-1",
        tool_name="search",
        tenant_id="tenant-1",
        user_id="user-1",
        invoke_from=InvokeFrom.SERVICE_API,
        tool_invoke_from=ToolInvokeFrom.PLUGIN,
        credential_id=None,
        execution_driver=None,
        knowledge_retrieval=knowledge_retrieval,
    )


def test_hardcoded_provider_icon_success():
    provider = SimpleNamespace(entity=SimpleNamespace(identity=SimpleNamespace(icon="icon.svg")))
    provider.provider_directory = "/providers/time"
    with patch.object(ToolManager, "get_hardcoded_provider", return_value=provider):
        with patch("core.tools.tool_manager.path.exists", return_value=True):
            with patch("core.tools.tool_manager.mimetypes.guess_type", return_value=("image/svg+xml", None)):
                icon_path, mime = ToolManager.get_hardcoded_provider_icon("time")
    assert icon_path.endswith("icon.svg")
    assert mime == "image/svg+xml"


def test_hardcoded_provider_icon_missing_raises():
    provider = SimpleNamespace(entity=SimpleNamespace(identity=SimpleNamespace(icon="icon.svg")))
    provider.provider_directory = "/providers/time"
    with patch.object(ToolManager, "get_hardcoded_provider", return_value=provider):
        with patch("core.tools.tool_manager.path.exists", return_value=False):
            with pytest.raises(ToolProviderNotFoundError, match="icon not found"):
                ToolManager.get_hardcoded_provider_icon("time")


def test_list_hardcoded_providers_cache_hit():
    ToolManager._hardcoded_providers = {"p": Mock()}
    ToolManager._builtin_providers_loaded = True
    assert list(ToolManager.list_hardcoded_providers()) == list(ToolManager._hardcoded_providers.values())


def test_clear_hardcoded_providers_cache_resets():
    ToolManager._hardcoded_providers = {"p": Mock()}
    ToolManager._builtin_providers_loaded = True
    ToolManager.clear_hardcoded_providers_cache()
    assert ToolManager._hardcoded_providers == {}
    assert ToolManager._builtin_providers_loaded is False


def test_list_hardcoded_providers_internal_loader():
    good_provider = SimpleNamespace(
        entity=SimpleNamespace(identity=SimpleNamespace(name="good")),
        get_tools=lambda: [SimpleNamespace(entity=SimpleNamespace(identity=SimpleNamespace(name="tool-a", label="A")))],
    )
    provider_class = Mock(return_value=good_provider)

    with patch("core.tools.tool_manager.listdir", return_value=["good", "bad", "__skip"]):
        with patch("core.tools.tool_manager.path.isdir", side_effect=lambda p: "good" in p or "bad" in p):
            with patch(
                "core.tools.tool_manager.load_single_subclass_from_source",
                side_effect=[provider_class, RuntimeError("boom")],
            ):
                ToolManager._hardcoded_providers = {}
                ToolManager._builtin_tools_labels = {}
                providers = list(ToolManager._list_hardcoded_providers())

    assert providers == [good_provider]
    assert ToolManager._hardcoded_providers["good"] is good_provider
    assert ToolManager._builtin_tools_labels["tool-a"] == "A"
    assert ToolManager._builtin_providers_loaded is True


@dataclass(frozen=True)
class _ExternalIdentity:
    name: str
    label: str = ""


@dataclass(frozen=True)
class _ExternalEntity:
    identity: _ExternalIdentity


@dataclass(frozen=True)
class _ExternalTool:
    entity: _ExternalEntity


class _ExternalProvider:
    created = 0
    entity = _ExternalEntity(_ExternalIdentity("external"))

    def __init__(self) -> None:
        type(self).created += 1

    def get_tools(self) -> list[_ExternalTool]:
        return [_ExternalTool(_ExternalEntity(_ExternalIdentity("external-tool", "External")))]


def test_registered_external_provider_classes_join_hardcoded_providers():
    ToolManager._builtin_providers_loaded = True

    ToolManager.register_hardcoded_provider_class(_ExternalProvider)
    ToolManager.register_hardcoded_provider_class(_ExternalProvider)
    assert ToolManager._builtin_providers_loaded is False

    with patch("core.tools.tool_manager.listdir", return_value=[]):
        ToolManager._hardcoded_providers = {}
        ToolManager._builtin_tools_labels = {}
        providers = list(ToolManager._list_hardcoded_providers())

    assert [type(provider) for provider in providers] == [_ExternalProvider]
    assert _ExternalProvider.created == 1
    assert ToolManager._hardcoded_providers["external"] is providers[0]
    assert ToolManager._builtin_tools_labels["external-tool"] == "External"


def test_get_tool_label_loads_cache_and_handles_missing():
    ToolManager._builtin_tools_labels = {}

    def _load():
        ToolManager._builtin_tools_labels["tool-a"] = "Label A"

    with patch.object(ToolManager, "load_hardcoded_providers_cache", side_effect=_load):
        assert ToolManager.get_tool_label("tool-a") == "Label A"
        assert ToolManager.get_tool_label("missing") is None


@pytest.mark.parametrize("database_scheme", ["mysql", "postgresql"])
def test_list_default_builtin_providers_uses_persisted_defaults(
    monkeypatch: pytest.MonkeyPatch,
    tool_database: _ToolDatabase,
    database_scheme: str,
):
    tenant_id = "00000000-0000-0000-0000-000000000001"
    default_provider = _builtin_provider(
        provider_id="00000000-0000-0000-0000-000000000002",
        tenant_id=tenant_id,
        name="default",
        is_default=True,
    )
    older_provider = _builtin_provider(
        provider_id="00000000-0000-0000-0000-000000000003",
        tenant_id=tenant_id,
        name="older",
        is_default=False,
    )
    other_tenant_provider = _builtin_provider(
        provider_id="00000000-0000-0000-0000-000000000004",
        tenant_id="00000000-0000-0000-0000-000000000005",
        name="foreign",
    )
    default_provider.created_at = datetime(2026, 1, 2)
    older_provider.created_at = datetime(2026, 1, 1)
    tool_database.session.add_all([default_provider, older_provider, other_tenant_provider])
    tool_database.session.commit()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    monkeypatch.setattr(
        "core.tools.tool_manager.dify_config",
        SimpleNamespace(SQLALCHEMY_DATABASE_URI_SCHEME=database_scheme),
    )

    postgresql_statements = []

    def translate_postgresql_distinct_on(_connection, _cursor, statement, parameters, _context, _executemany):
        if "SELECT DISTINCT ON (tenant_id, provider) id" not in statement:
            return statement, parameters

        postgresql_statements.append(statement)
        sqlite_statement = """
            SELECT id FROM (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY tenant_id, provider
                           ORDER BY is_default DESC, created_at DESC
                       ) AS rn
                FROM tool_builtin_providers
                WHERE tenant_id = ?
            ) ranked WHERE rn = 1
        """
        return sqlite_statement, parameters

    if database_scheme == "postgresql":
        event.listen(
            tool_database.engine,
            "before_cursor_execute",
            translate_postgresql_distinct_on,
            retval=True,
        )

    try:
        providers = ToolManager.list_default_builtin_providers(tenant_id)
    finally:
        if database_scheme == "postgresql":
            event.remove(
                tool_database.engine,
                "before_cursor_execute",
                translate_postgresql_distinct_on,
            )

    assert [provider.id for provider in providers] == [default_provider.id]
    if database_scheme == "postgresql":
        assert postgresql_statements


def test_list_providers_from_api_covers_builtin_api_workflow_and_mcp(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    tenant_id = "00000000-0000-0000-0000-000000000001"
    hardcoded_controller = SimpleNamespace(entity=SimpleNamespace(identity=SimpleNamespace(name="hardcoded")))
    plugin_controller = _plugin_controller(name="plugin-provider", tenant_id=tenant_id)

    api_db_provider_good = _api_provider(
        provider_id="00000000-0000-0000-0000-000000000002", tenant_id=tenant_id, name="api-good"
    )
    api_db_provider_bad = _api_provider(
        provider_id="00000000-0000-0000-0000-000000000003", tenant_id=tenant_id, name="api-bad"
    )
    api_controller = SimpleNamespace(provider_id=api_db_provider_good.id)

    workflow_db_provider_good = _workflow_provider(
        provider_id="00000000-0000-0000-0000-000000000004", tenant_id=tenant_id, name="workflow-good"
    )
    workflow_db_provider_bad = _workflow_provider(
        provider_id="00000000-0000-0000-0000-000000000005", tenant_id=tenant_id, name="workflow-bad"
    )
    workflow_controller = SimpleNamespace(provider_id=workflow_db_provider_good.id)
    tool_database.session.add_all(
        [
            api_db_provider_good,
            api_db_provider_bad,
            _api_provider(
                provider_id="00000000-0000-0000-0000-000000000006",
                tenant_id="00000000-0000-0000-0000-000000000099",
                name="foreign-api",
            ),
            workflow_db_provider_good,
            workflow_db_provider_bad,
            _workflow_provider(
                provider_id="00000000-0000-0000-0000-000000000007",
                tenant_id="00000000-0000-0000-0000-000000000099",
                name="foreign-workflow",
            ),
        ]
    )
    tool_database.session.commit()

    _setup_list_providers_from_api_mocks(
        monkeypatch,
        tool_database=tool_database,
        hardcoded_controller=hardcoded_controller,
        plugin_controller=plugin_controller,
        api_controller=api_controller,
        workflow_controller=workflow_controller,
    )
    providers = ToolManager.list_providers_from_api(user_id="user-1", tenant_id=tenant_id, typ="")

    names = {provider.name for provider in providers}
    assert {"hardcoded", "plugin-provider", "api-provider", "workflow-provider", "mcp-provider"} <= names


@pytest.mark.usefixtures("unbound_session_factory")
def test_get_api_provider_controller_returns_controller_and_credentials(tool_database: _ToolDatabase):
    tenant_id = "00000000-0000-0000-0000-000000000001"
    provider = _api_provider(provider_id="00000000-0000-0000-0000-000000000002", tenant_id=tenant_id)
    tool_database.session.add(provider)
    tool_database.session.commit()
    with Session(tool_database.engine) as session:
        built_controller, credentials = ToolManager.get_api_provider_controller(tenant_id, provider.id, session=session)

    assert built_controller.provider_id == provider.id
    assert built_controller.tenant_id == tenant_id
    assert built_controller.tools == []
    assert credentials == provider.credentials


@pytest.mark.usefixtures("unbound_session_factory")
def test_user_get_api_provider_masks_credentials_and_adds_labels(tool_database: _ToolDatabase):
    tenant_id = "00000000-0000-0000-0000-000000000001"
    provider = _api_provider(provider_id="00000000-0000-0000-0000-000000000002", tenant_id=tenant_id)
    tool_database.session.add(provider)
    tool_database.session.commit()
    cache = NoOpProviderCredentialCache()
    encrypter = ProviderConfigEncrypter(
        tenant_id=tenant_id,
        config=[BasicProviderConfig(name="api_key_value", type=ProviderConfigType.SECRET_INPUT)],
        provider_config_cache=cache,
    )
    with (
        patch("core.tools.tool_manager.create_tool_provider_encrypter", return_value=(encrypter, cache)),
        patch("core.tools.tool_manager.ToolLabelManager.get_tool_labels", return_value=["search"]),
        Session(tool_database.engine) as session,
    ):
        user_payload = ToolManager.user_get_api_provider(provider.name, tenant_id, session=session)

    assert user_payload["credentials"]["api_key_value"] == "******"
    assert user_payload["labels"] == ["search"]


@pytest.mark.usefixtures("unbound_session_factory")
def test_get_api_provider_controller_not_found_raises(tool_database: _ToolDatabase):
    provider_id = "00000000-0000-0000-0000-000000000002"
    tool_database.session.add(
        _api_provider(
            provider_id=provider_id,
            tenant_id="00000000-0000-0000-0000-000000000099",
        )
    )
    tool_database.session.commit()

    with (
        Session(tool_database.engine) as session,
        pytest.raises(ToolProviderNotFoundError, match=f"api provider {provider_id} not found"),
    ):
        ToolManager.get_api_provider_controller("00000000-0000-0000-0000-000000000001", provider_id, session=session)


@pytest.mark.usefixtures("unbound_session_factory")
def test_user_get_api_provider_rejects_another_tenants_provider(tool_database: _ToolDatabase):
    provider = _api_provider(
        provider_id="00000000-0000-0000-0000-000000000002",
        tenant_id="00000000-0000-0000-0000-000000000099",
    )
    tool_database.session.add(provider)
    tool_database.session.commit()

    with (
        Session(tool_database.engine) as session,
        pytest.raises(ValueError, match=f"you have not added provider {provider.name}"),
    ):
        ToolManager.user_get_api_provider(provider.name, "00000000-0000-0000-0000-000000000001", session=session)


@pytest.mark.usefixtures("unbound_session_factory")
@pytest.mark.parametrize("auth_type", ["api_key_header", "api_key"])
def test_get_api_provider_controller_maps_api_key_header_auth(tool_database: _ToolDatabase, auth_type: str):
    """Persisted header auth, including its legacy spelling, must expose the header credential field."""
    tenant_id = "00000000-0000-0000-0000-000000000001"
    provider = _api_provider(provider_id="00000000-0000-0000-0000-000000000002", tenant_id=tenant_id)
    provider.credentials_str = json.dumps({"auth_type": auth_type, "api_key_value": "secret"})
    tool_database.session.add(provider)
    tool_database.session.commit()

    with Session(tool_database.engine) as session:
        built_controller, _ = ToolManager.get_api_provider_controller(tenant_id, provider.id, session=session)

    schema_names = {config.name for config in built_controller.entity.credentials_schema}
    assert "api_key_header" in schema_names


@pytest.mark.usefixtures("unbound_session_factory")
def test_user_get_api_provider_tolerates_invalid_credentials_json_unmasked(tool_database: _ToolDatabase):
    """An invalid persisted credential document must yield empty credentials when masking is disabled."""
    tenant_id = "00000000-0000-0000-0000-000000000001"
    provider = _api_provider(provider_id="00000000-0000-0000-0000-000000000002", tenant_id=tenant_id)
    provider.credentials_str = "not-json"
    tool_database.session.add(provider)
    tool_database.session.commit()
    cache = NoOpProviderCredentialCache()
    encrypter = ProviderConfigEncrypter(
        tenant_id=tenant_id,
        config=[BasicProviderConfig(name="api_key_value", type=ProviderConfigType.SECRET_INPUT)],
        provider_config_cache=cache,
    )
    with (
        patch("core.tools.tool_manager.create_tool_provider_encrypter", return_value=(encrypter, cache)),
        patch("core.tools.tool_manager.ToolLabelManager.get_tool_labels", return_value=[]),
        Session(tool_database.engine) as session,
    ):
        user_payload = ToolManager.user_get_api_provider(provider.name, tenant_id, mask=False, session=session)

    assert user_payload["credentials"] == {}


@pytest.mark.usefixtures("unbound_session_factory")
def test_user_get_api_provider_tolerates_invalid_icon_json_and_header_auth(tool_database: _ToolDatabase):
    """An invalid persisted icon must use the default icon while header credentials remain masked."""
    tenant_id = "00000000-0000-0000-0000-000000000001"
    provider = _api_provider(provider_id="00000000-0000-0000-0000-000000000002", tenant_id=tenant_id)
    provider.icon = "not-json"
    provider.credentials_str = '{"auth_type":"api_key_header","api_key_value":"secret"}'
    tool_database.session.add(provider)
    tool_database.session.commit()
    cache = NoOpProviderCredentialCache()
    encrypter = ProviderConfigEncrypter(
        tenant_id=tenant_id,
        config=[BasicProviderConfig(name="api_key_value", type=ProviderConfigType.SECRET_INPUT)],
        provider_config_cache=cache,
    )
    with (
        patch("core.tools.tool_manager.create_tool_provider_encrypter", return_value=(encrypter, cache)),
        patch("core.tools.tool_manager.ToolLabelManager.get_tool_labels", return_value=[]),
        Session(tool_database.engine) as session,
    ):
        user_payload = ToolManager.user_get_api_provider(provider.name, tenant_id, session=session)

    assert user_payload["icon"] == {"background": "#252525", "content": "\ud83d\ude01"}
    assert user_payload["credentials"]["api_key_value"] == "******"


def test_get_mcp_provider_controller_returns_controller(monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase):
    provider_entity = SimpleNamespace(provider_icon={"background": "#111", "content": "M"})
    controller = Mock()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    with patch("core.tools.tool_manager.MCPToolManageService") as mock_service_cls:
        mock_service = mock_service_cls.return_value
        mock_service.get_provider_by_persisted_reference.return_value = provider_entity
        with patch("core.tools.tool_manager.MCPToolProviderController.from_db", return_value=controller):
            built = ToolManager.get_mcp_provider_controller("tenant-1", "mcp-1")
        assert built is controller
        assert isinstance(mock_service_cls.call_args.kwargs["session"], Session)


def test_generate_mcp_tool_icon_url_returns_provider_icon(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    provider_entity = SimpleNamespace(provider_icon={"background": "#111", "content": "M"})
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    with patch("core.tools.tool_manager.MCPToolManageService") as mock_service_cls:
        mock_service = mock_service_cls.return_value
        mock_service.get_provider_entity_by_persisted_reference.return_value = provider_entity
        assert ToolManager.generate_mcp_tool_icon_url("tenant-1", "mcp-1") == provider_entity.provider_icon
        assert isinstance(mock_service_cls.call_args.kwargs["session"], Session)


def test_get_mcp_provider_controller_missing_raises(monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase):
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)
    with patch("core.tools.tool_manager.MCPToolManageService") as mock_service_cls:
        mock_service_cls.return_value.get_provider_by_persisted_reference.side_effect = ValueError("missing")
        with pytest.raises(ToolProviderNotFoundError, match="mcp provider mcp-1 not found"):
            ToolManager.get_mcp_provider_controller("tenant-1", "mcp-1")


def test_generate_tool_icon_urls_for_builtin_and_plugin(config_overrides: Callable[..., None]):
    config_overrides(CONSOLE_API_URL="https://console.example.com")
    builtin_url = ToolManager.generate_builtin_tool_icon_url("time")
    plugin_url = ToolManager.generate_plugin_tool_icon_url("tenant-1", "icon.svg")

    assert builtin_url.endswith("/tool-provider/builtin/time/icon")
    assert "/plugin/icon" in plugin_url


def test_generate_tool_icon_urls_for_workflow_and_api(monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase):
    tenant_id = "00000000-0000-0000-0000-000000000001"
    workflow_provider = _workflow_provider(
        provider_id="00000000-0000-0000-0000-000000000002",
        tenant_id=tenant_id,
    )
    api_provider = _api_provider(
        provider_id="00000000-0000-0000-0000-000000000003",
        tenant_id=tenant_id,
        icon='{"background":"#333","content":"A"}',
    )
    tool_database.session.add_all([workflow_provider, api_provider])
    tool_database.session.commit()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)

    assert ToolManager.generate_workflow_tool_icon_url(tenant_id, workflow_provider.id) == {
        "background": "#222",
        "content": "W",
    }
    assert ToolManager.generate_api_tool_icon_url(tenant_id, api_provider.id) == {
        "background": "#333",
        "content": "A",
    }


def test_generate_tool_icon_urls_missing_workflow_and_api_use_default(
    monkeypatch: pytest.MonkeyPatch, tool_database: _ToolDatabase
):
    tenant_id = "00000000-0000-0000-0000-000000000001"
    foreign_tenant_id = "00000000-0000-0000-0000-000000000099"
    workflow_provider_id = "00000000-0000-0000-0000-000000000002"
    api_provider_id = "00000000-0000-0000-0000-000000000003"
    tool_database.session.add_all(
        [
            _workflow_provider(provider_id=workflow_provider_id, tenant_id=foreign_tenant_id),
            _api_provider(provider_id=api_provider_id, tenant_id=foreign_tenant_id),
        ]
    )
    tool_database.session.commit()
    monkeypatch.setattr("core.tools.tool_manager.db", tool_database)

    assert ToolManager.generate_workflow_tool_icon_url(tenant_id, workflow_provider_id)["background"] == "#252525"
    assert ToolManager.generate_api_tool_icon_url(tenant_id, api_provider_id)["background"] == "#252525"


def test_get_tool_icon_for_builtin_provider_variants():
    plugin_provider = _plugin_controller(name="plugin-provider", icon="plugin.svg", tenant_id="tenant-1")

    with patch.object(ToolManager, "get_builtin_provider", return_value=plugin_provider):
        with patch.object(ToolManager, "generate_plugin_tool_icon_url", return_value="plugin-icon"):
            assert ToolManager.get_tool_icon("tenant-1", ToolProviderType.BUILT_IN, "plugin-provider") == "plugin-icon"

    with patch.object(ToolManager, "get_builtin_provider", return_value=SimpleNamespace()):
        with patch.object(ToolManager, "generate_builtin_tool_icon_url", return_value="builtin-icon"):
            assert ToolManager.get_tool_icon("tenant-1", ToolProviderType.BUILT_IN, "time") == "builtin-icon"


def test_get_tool_icon_for_api_workflow_and_mcp():
    with patch.object(ToolManager, "generate_api_tool_icon_url", return_value={"background": "#000"}):
        assert ToolManager.get_tool_icon("tenant-1", ToolProviderType.API, "api-1") == {"background": "#000"}

    with patch.object(ToolManager, "generate_workflow_tool_icon_url", return_value={"background": "#111"}):
        assert ToolManager.get_tool_icon("tenant-1", ToolProviderType.WORKFLOW, "wf-1") == {"background": "#111"}

    with patch.object(ToolManager, "generate_mcp_tool_icon_url", return_value={"background": "#222"}):
        assert ToolManager.get_tool_icon("tenant-1", ToolProviderType.MCP, "mcp-1") == {"background": "#222"}


def test_get_tool_icon_plugin_error_returns_default():
    plugin_provider = _plugin_controller(name="plugin-provider", icon="plugin.svg", tenant_id="tenant-1")

    with patch.object(ToolManager, "get_plugin_provider", return_value=plugin_provider):
        with patch.object(ToolManager, "generate_plugin_tool_icon_url", side_effect=RuntimeError("fail")):
            icon = ToolManager.get_tool_icon("tenant-1", ToolProviderType.PLUGIN, "plugin-provider")
            assert icon["background"] == "#252525"


def test_get_tool_icon_invalid_provider_type_raises():
    with pytest.raises(ValueError, match="provider type"):
        ToolManager.get_tool_icon("tenant-1", "invalid", "x")  # type: ignore[arg-type]


def test_convert_tool_parameters_type_agent_and_workflow_branches():
    file_param = ToolParameter.get_simple_instance(
        name="file",
        llm_description="file",
        typ=ToolParameter.ToolParameterType.FILE,
        required=True,
    )
    file_param.form = ToolParameter.ToolParameterForm.FORM

    with pytest.raises(ValueError, match="file type parameter file not supported in agent"):
        ToolManager._convert_tool_parameters_type(
            parameters=[file_param],
            variable_pool=None,
            tool_configurations={"file": "x"},
            typ="agent",
        )

    text_param = ToolParameter.get_simple_instance(
        name="text",
        llm_description="text",
        typ=ToolParameter.ToolParameterType.STRING,
        required=False,
    )
    text_param.form = ToolParameter.ToolParameterForm.FORM
    plain = ToolManager._convert_tool_parameters_type(
        parameters=[text_param],
        variable_pool=None,
        tool_configurations={"text": "hello"},
        typ="workflow",
    )
    assert plain == {"text": "hello"}

    variable_pool = VariablePool()
    variable_pool.add(["sys", "query"], "from-variable")

    with patch("core.tools.tool_manager.convert_template", return_value=SimpleNamespace(text="from-template")):
        mixed = ToolManager._convert_tool_parameters_type(
            parameters=[text_param],
            variable_pool=variable_pool,
            tool_configurations={"text": {"type": "mixed", "value": "Hello {{name}}"}},
            typ="workflow",
        )
    assert mixed == {"text": "from-template"}

    variable = ToolManager._convert_tool_parameters_type(
        parameters=[text_param],
        variable_pool=variable_pool,
        tool_configurations={"text": {"type": "variable", "value": ["sys", "query"]}},
        typ="workflow",
    )
    assert variable == {"text": "from-variable"}


def test_convert_tool_parameters_type_constant_branch():
    text_param = ToolParameter.get_simple_instance(
        name="text",
        llm_description="text",
        typ=ToolParameter.ToolParameterType.STRING,
        required=False,
    )
    text_param.form = ToolParameter.ToolParameterForm.FORM
    variable_pool = VariablePool()

    constant = ToolManager._convert_tool_parameters_type(
        parameters=[text_param],
        variable_pool=variable_pool,
        tool_configurations={"text": {"type": "constant", "value": "fixed"}},
        typ="workflow",
    )

    assert constant == {"text": "fixed"}


def test_convert_tool_parameters_type_model_selector_from_legacy_top_level_config():
    model_param = ToolParameter.get_simple_instance(
        name="vision_llm_model",
        llm_description="vision model",
        typ=ToolParameter.ToolParameterType.MODEL_SELECTOR,
        required=True,
    )
    model_param.form = ToolParameter.ToolParameterForm.FORM
    variable_pool = VariablePool()

    runtime_parameters = ToolManager._convert_tool_parameters_type(
        parameters=[model_param],
        variable_pool=variable_pool,
        tool_configurations={
            "vision_llm_model": {
                "type": "constant",
                "value": "",
                "provider": "langgenius/tongyi/tongyi",
                "model": "qwen3-vl-plus",
                "model_type": "llm",
                "mode": "chat",
            }
        },
        typ="workflow",
    )

    assert runtime_parameters == {
        "vision_llm_model": {
            "provider": "langgenius/tongyi/tongyi",
            "model": "qwen3-vl-plus",
            "model_type": "llm",
            "mode": "chat",
        }
    }


def test_convert_tool_parameters_type_model_selector_from_constant_value_config():
    model_param = ToolParameter.get_simple_instance(
        name="tts_model",
        llm_description="tts model",
        typ=ToolParameter.ToolParameterType.MODEL_SELECTOR,
        required=True,
    )
    model_param.form = ToolParameter.ToolParameterForm.FORM
    variable_pool = VariablePool()

    runtime_parameters = ToolManager._convert_tool_parameters_type(
        parameters=[model_param],
        variable_pool=variable_pool,
        tool_configurations={
            "tts_model": {
                "type": "constant",
                "value": {
                    "provider": "langgenius/tongyi/tongyi",
                    "model": "qwen3-tts-flash",
                    "model_type": "tts",
                    "language": "Chinese",
                    "voice": "Cherry",
                },
            }
        },
        typ="workflow",
    )

    assert runtime_parameters == {
        "tts_model": {
            "provider": "langgenius/tongyi/tongyi",
            "model": "qwen3-tts-flash",
            "model_type": "tts",
            "language": "Chinese",
            "voice": "Cherry",
        }
    }

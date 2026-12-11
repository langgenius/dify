"""Unit tests for built-in tool management and its persisted credential state."""

import json
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import override
from unittest.mock import MagicMock

import httpx
import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from core.entities.provider_entities import ProviderConfig, ProviderConfigType, SecretState
from core.helper.provider_encryption import ProviderConfigEncrypter
from core.plugin.entities.oauth import OAuthSchema
from core.plugin.entities.plugin_daemon import CredentialType
from core.plugin.impl import base as client_module
from core.plugin.impl.oauth import OAuthHandler
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolProviderEntityWithPlugin, ToolProviderIdentity
from core.tools.plugin_tool.provider import PluginToolProviderController
from models.tools import BuiltinToolProvider, ToolOAuthSystemClient, ToolOAuthTenantClient
from repositories.credentials.query_repository import CredentialQueryRepository
from services.tools import builtin_tools_manage_service as service_module
from services.tools.builtin_tools_manage_service import BuiltinToolManageService


@pytest.fixture
def repository_session(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """Bind service-owned sessions to the shared SQLite session's engine."""
    monkeypatch.setattr(service_module, "db", SimpleNamespace(engine=sqlite_session.get_bind()))
    return sqlite_session


def _persist_provider(
    session: Session,
    *,
    credential_id: str = "cred-1",
    tenant_id: str = "tenant-1",
    user_id: str = "user-1",
    provider: str = "google",
    name: str = "Google 1",
    credentials: dict[str, str] | None = None,
    is_default: bool = False,
) -> BuiltinToolProvider:
    db_provider = BuiltinToolProvider(
        tenant_id=tenant_id,
        user_id=user_id,
        provider=provider,
        name=name,
        encrypted_credentials=json.dumps(credentials or {"key": "encrypted"}),
        credential_type=CredentialType.API_KEY,
        is_default=is_default,
    )
    db_provider.id = credential_id
    session.add(db_provider)
    session.commit()
    return db_provider


def _persist_tenant_oauth_client(
    session: Session,
    *,
    tenant_id: str = "tenant-1",
    plugin_id: str = "langgenius/google",
    provider: str = "google",
    enabled: bool = True,
    encrypted_params: str = '{"encrypted": "data"}',
) -> ToolOAuthTenantClient:
    client = ToolOAuthTenantClient(tenant_id=tenant_id, plugin_id=plugin_id, provider=provider)
    client.enabled = enabled
    client.encrypted_oauth_params = encrypted_params
    session.add(client)
    session.commit()
    return client


def _persist_system_oauth_client(
    session: Session,
    *,
    plugin_id: str = "langgenius/google",
    provider: str = "google",
) -> ToolOAuthSystemClient:
    client = ToolOAuthSystemClient(plugin_id=plugin_id, provider=provider, encrypted_oauth_params="enc")
    session.add(client)
    session.commit()
    return client


class TestDeleteCustomOauthClientParams:
    def test_deletes_matching_tenant_only(self, repository_session: Session) -> None:
        _persist_tenant_oauth_client(repository_session, tenant_id="tenant-1")
        _persist_tenant_oauth_client(repository_session, tenant_id="tenant-2")

        result = BuiltinToolManageService.delete_custom_oauth_client_params("tenant-1", "google")

        assert result == {"result": "success"}
        repository_session.expire_all()
        clients = repository_session.scalars(select(ToolOAuthTenantClient)).all()
        assert [client.tenant_id for client in clients] == ["tenant-2"]


class TestListBuiltinToolProviderTools:
    def test_transforms_each_tool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        controller = MagicMock()
        controller.get_tools.return_value = [MagicMock(), MagicMock()]
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=controller))
        convert = MagicMock(return_value=MagicMock())
        monkeypatch.setattr(service_module.ToolTransformService, "convert_tool_entity_to_api_entity", convert)
        monkeypatch.setattr(service_module.ToolLabelManager, "get_tool_labels", MagicMock(return_value=[]))

        result = BuiltinToolManageService.list_builtin_tool_provider_tools("tenant-1", "google")

        assert len(result) == 2
        assert convert.call_count == 2

    def test_empty_tools(self, monkeypatch: pytest.MonkeyPatch) -> None:
        controller = MagicMock()
        controller.get_tools.return_value = list[object]()
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=controller))

        assert BuiltinToolManageService.list_builtin_tool_provider_tools("t", "p") == []


class TestGetBuiltinToolProviderInfo:
    def test_raises_when_not_found(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(BuiltinToolManageService, "get_builtin_provider", MagicMock(return_value=None))
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=MagicMock()))

        with pytest.raises(ValueError, match="you have not added provider"):
            BuiltinToolManageService.get_builtin_tool_provider_info("t", "no")

    def test_clears_original_credentials(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(BuiltinToolManageService, "get_builtin_provider", MagicMock(return_value=MagicMock()))
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=MagicMock()))
        entity = MagicMock()
        monkeypatch.setattr(
            service_module.ToolTransformService,
            "builtin_provider_to_user_provider",
            MagicMock(return_value=entity),
        )

        result = BuiltinToolManageService.get_builtin_tool_provider_info("t", "google")

        assert result.original_credentials == {}


class TestListBuiltinProviderCredentialsSchema:
    def test_returns_schema(self, monkeypatch: pytest.MonkeyPatch) -> None:
        controller = MagicMock()
        controller.get_credentials_schema_by_type.return_value = [{"f": "k"}]
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=controller))

        result = BuiltinToolManageService.list_builtin_provider_credentials_schema("g", CredentialType.API_KEY, "t")

        assert result == [{"f": "k"}]


class TestGetBuiltinToolProviderIcon:
    def test_returns_bytes_and_mime(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            service_module.ToolManager,
            "get_hardcoded_provider_icon",
            MagicMock(return_value=("/icon.svg", "image/svg+xml")),
        )
        path = MagicMock()
        path.return_value.read_bytes.return_value = b"<svg/>"
        monkeypatch.setattr(service_module, "Path", path)

        icon, mime = BuiltinToolManageService.get_builtin_tool_provider_icon("google")

        assert icon == b"<svg/>"
        assert mime == "image/svg+xml"


class TestIsOauthSystemClientExists:
    def test_true_when_exists(self, repository_session: Session) -> None:
        _persist_system_oauth_client(repository_session)

        assert BuiltinToolManageService.is_oauth_system_client_exists("google") is True

    def test_false_when_missing(self, repository_session: Session) -> None:
        _persist_system_oauth_client(repository_session, plugin_id="langgenius/slack", provider="slack")

        assert BuiltinToolManageService.is_oauth_system_client_exists("google") is False


class TestIsOauthCustomClientEnabled:
    def test_true_when_enabled(self, repository_session: Session) -> None:
        _persist_tenant_oauth_client(repository_session)

        assert BuiltinToolManageService.is_oauth_custom_client_enabled("tenant-1", "google") is True

    def test_false_when_disabled_or_other_tenant(self, repository_session: Session) -> None:
        _persist_tenant_oauth_client(repository_session, tenant_id="tenant-1", enabled=False)
        _persist_tenant_oauth_client(repository_session, tenant_id="tenant-2", enabled=True)

        assert BuiltinToolManageService.is_oauth_custom_client_enabled("tenant-1", "google") is False


class _RecordingLock:
    """Redis lock stand-in that records when it is held and runs a hook just before release."""

    def __init__(self, events: list[str], on_release: Callable[[], None] | None = None) -> None:
        self._events = events
        self._on_release = on_release

    def __enter__(self) -> "_RecordingLock":
        self._events.append("acquire")
        return self

    def __exit__(self, *exc_info: object) -> None:
        if self._on_release is not None:
            self._on_release()
        self._events.append("release")


class TestAddBuiltinToolProvider:
    @pytest.fixture
    def events(self) -> list[str]:
        return []

    @pytest.fixture
    def controller(self, monkeypatch: pytest.MonkeyPatch, events: list[str]) -> PluginToolProviderController:
        controller = PluginToolProviderController(
            entity=ToolProviderEntityWithPlugin(
                identity=ToolProviderIdentity(
                    author="author",
                    name="google",
                    description=I18nObject(en_US="Google"),
                    icon="icon.svg",
                    label=I18nObject(en_US="Google"),
                ),
                credentials_schema=[ProviderConfig(name="key", type=ProviderConfigType.TEXT_INPUT)],
                plugin_id="langgenius/google",
                tools=[],
            ),
            plugin_id="langgenius/google",
            plugin_unique_identifier="langgenius/google:0.0.1",
            tenant_id="tenant-1",
        )

        def validate_credentials(user_id: str, credentials: dict[str, str]) -> None:
            assert user_id == "u"
            assert credentials == {"key": "value"}
            events.append("validate")

        monkeypatch.setattr(controller, "_validate_credentials", validate_credentials)
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", lambda *_: controller)
        return controller

    def _install_lock(
        self,
        monkeypatch: pytest.MonkeyPatch,
        events: list[str],
        on_release: Callable[[], None] | None = None,
    ) -> None:
        lock = _RecordingLock(events, on_release)
        monkeypatch.setattr(service_module.redis_client, "lock", lambda *_, **__: lock)

    def _count_providers(self, repository_session: Session) -> int:
        with Session(repository_session.get_bind()) as session:
            return len(session.scalars(select(BuiltinToolProvider)).all())

    def test_validates_credentials_before_acquiring_lock(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
        controller: PluginToolProviderController,
        events: list[str],
    ) -> None:
        self._install_lock(monkeypatch, events)

        result = BuiltinToolManageService.add_builtin_tool_provider(
            "u", CredentialType.API_KEY, "tenant-1", "google", {"key": "value"}, name="Google 1"
        )

        assert result["result"] == "success"
        assert events == ["validate", "acquire", "release"]
        provider = repository_session.get(BuiltinToolProvider, result["id"])
        assert provider is not None
        assert provider.credentials == {"key": "value"}

    def test_commits_credential_before_releasing_lock(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
        controller: PluginToolProviderController,
        events: list[str],
    ) -> None:
        counts_at_release: list[int] = []
        self._install_lock(
            monkeypatch, events, on_release=lambda: counts_at_release.append(self._count_providers(repository_session))
        )

        BuiltinToolManageService.add_builtin_tool_provider(
            "u", CredentialType.API_KEY, "tenant-1", "google", {"key": "value"}, name="Google 1"
        )

        assert counts_at_release == [1]

    def test_does_not_lock_or_save_when_validation_fails(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
        controller: PluginToolProviderController,
        events: list[str],
    ) -> None:
        self._install_lock(monkeypatch, events)

        def reject_credentials(user_id: str, credentials: dict[str, str]) -> None:
            raise ValueError("invalid api key")

        monkeypatch.setattr(controller, "_validate_credentials", reject_credentials)

        with pytest.raises(ValueError, match="invalid api key"):
            BuiltinToolManageService.add_builtin_tool_provider(
                "u", CredentialType.API_KEY, "tenant-1", "google", {"key": "bad"}
            )

        assert events == []
        assert self._count_providers(repository_session) == 0

    def test_checks_count_limit_inside_lock(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
        controller: PluginToolProviderController,
        events: list[str],
    ) -> None:
        _persist_provider(repository_session, credential_id="cred-1")
        monkeypatch.setattr(BuiltinToolManageService, "__MAX_BUILTIN_TOOL_PROVIDER_COUNT__", 1)
        self._install_lock(monkeypatch, events)

        with pytest.raises(ValueError, match="maximum number of providers"):
            BuiltinToolManageService.add_builtin_tool_provider(
                "u", CredentialType.API_KEY, "tenant-1", "google", {"key": "value"}
            )

        assert events == ["validate", "acquire", "release"]
        assert self._count_providers(repository_session) == 1

    def test_rejects_duplicate_name_inside_lock(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
        controller: PluginToolProviderController,
        events: list[str],
    ) -> None:
        _persist_provider(repository_session, credential_id="cred-1", name="Google 1")
        self._install_lock(monkeypatch, events)

        with pytest.raises(ValueError, match="already used"):
            BuiltinToolManageService.add_builtin_tool_provider(
                "u", CredentialType.API_KEY, "tenant-1", "google", {"key": "value"}, name="Google 1"
            )

        assert events == ["validate", "acquire", "release"]
        assert self._count_providers(repository_session) == 1


class TestDeleteBuiltinToolProvider:
    def test_raises_when_not_found(self, repository_session: Session) -> None:
        with pytest.raises(ValueError, match="you have not added provider"):
            BuiltinToolManageService.delete_builtin_tool_provider("tenant-1", "google", "missing")

    def test_deletes_provider_and_clears_cache(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
    ) -> None:
        _persist_provider(repository_session, credential_id="cred-1")
        _persist_provider(repository_session, credential_id="cred-other", tenant_id="tenant-2")
        cache = MagicMock()
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=MagicMock()))
        monkeypatch.setattr(
            BuiltinToolManageService,
            "create_tool_encrypter",
            MagicMock(return_value=(MagicMock(), cache)),
        )

        result = BuiltinToolManageService.delete_builtin_tool_provider("tenant-1", "google", "cred-1")

        assert result == {"result": "success"}
        cache.delete.assert_called_once()
        repository_session.expire_all()
        assert repository_session.get(BuiltinToolProvider, "cred-1") is None
        assert repository_session.get(BuiltinToolProvider, "cred-other") is not None


class TestSetDefaultProvider:
    def test_raises_when_not_found(self, repository_session: Session) -> None:
        with pytest.raises(ValueError, match="provider not found"):
            BuiltinToolManageService.set_default_provider("tenant-1", "google", "missing")

    def test_sets_target_and_clears_only_same_tenant_defaults(self, repository_session: Session) -> None:
        _persist_provider(
            repository_session,
            credential_id="target",
            user_id="user-2",
            name="Google target",
        )
        _persist_provider(repository_session, credential_id="old", name="Google old", is_default=True)
        _persist_provider(
            repository_session,
            credential_id="other-tenant",
            tenant_id="tenant-2",
            name="Other tenant",
            is_default=True,
        )

        result = BuiltinToolManageService.set_default_provider("tenant-1", "google", "target")

        assert result == {"result": "success"}
        repository_session.expire_all()
        target = repository_session.get(BuiltinToolProvider, "target")
        old = repository_session.get(BuiltinToolProvider, "old")
        other_tenant = repository_session.get(BuiltinToolProvider, "other-tenant")
        assert target is not None
        assert target.is_default is True
        assert old is not None
        assert old.is_default is False
        assert other_tenant is not None
        assert other_tenant.is_default is True


class TestUpdateBuiltinToolProvider:
    def test_raises_when_provider_not_exists(self, repository_session: Session) -> None:
        with pytest.raises(ValueError, match="you have not added provider"):
            BuiltinToolManageService.update_builtin_tool_provider("u", "tenant-1", "google", "missing")

    def test_updates_persisted_credentials_and_clears_cache(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
    ) -> None:
        _persist_provider(repository_session, credentials={"key": "old"})
        controller = MagicMock(need_credentials=True)
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=controller))
        encrypter = MagicMock()
        encrypter.decrypt.return_value = {"key": "old"}
        encrypter.encrypt.return_value = {"key": "new"}
        cache = MagicMock()
        monkeypatch.setattr(
            BuiltinToolManageService,
            "create_tool_encrypter",
            MagicMock(return_value=(encrypter, cache)),
        )

        events: list[str] = []

        def committed(_connection: Connection) -> None:
            events.append("commit")

        engine = repository_session.get_bind()
        event.listen(engine, "commit", committed)
        cache.delete.side_effect = lambda: events.append("invalidate")
        try:
            result = BuiltinToolManageService.update_builtin_tool_provider(
                "u", "tenant-1", "google", "cred-1", credentials={"key": "value"}
            )
        finally:
            event.remove(engine, "commit", committed)

        assert result == {"result": "success"}
        assert events == ["commit", "invalidate"]
        controller.validate_credentials.assert_called_once_with("u", {"key": "value"})
        cache.delete.assert_called_once()
        repository_session.expire_all()
        provider = repository_session.get(BuiltinToolProvider, "cred-1")
        assert provider is not None
        assert provider.credentials == {"key": "new"}


class TestGetOauthClientSchema:
    def test_returns_schema_dict(self, monkeypatch: pytest.MonkeyPatch) -> None:
        controller = MagicMock()
        controller.get_oauth_client_schema.return_value = list[object]()
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=controller))
        monkeypatch.setattr(BuiltinToolManageService, "is_oauth_custom_client_enabled", MagicMock(return_value=True))
        monkeypatch.setattr(BuiltinToolManageService, "is_oauth_system_client_exists", MagicMock(return_value=False))
        monkeypatch.setattr(
            BuiltinToolManageService, "_get_decrypted_custom_oauth_client_params", MagicMock(return_value={})
        )
        from tests.helpers.unit.config_override import apply_config_overrides

        apply_config_overrides(monkeypatch, CONSOLE_API_URL="https://api.example.com")

        result = BuiltinToolManageService.get_builtin_tool_provider_oauth_client_schema("t", "google")

        assert "schema" in result
        assert result["is_oauth_custom_client_enabled"] is True
        assert "redirect_uri" in result


class TestGetOauthClient:
    def test_system_client_binds_verified_package_and_reads_rotated_credentials(
        self, monkeypatch: pytest.MonkeyPatch, repository_session: Session
    ) -> None:
        identifier = f"langgenius/google:1.0.0@{'a' * 32}"
        controller = service_module.PluginToolProviderController(
            entity=ToolProviderEntityWithPlugin(
                identity=ToolProviderIdentity(
                    author="test",
                    name="google",
                    label=I18nObject(en_US="Google"),
                    description=I18nObject(en_US="Google"),
                    icon="icon.svg",
                ),
                plugin_id="langgenius/google",
                credentials_schema=[],
                tools=[],
                oauth_schema=OAuthSchema(),
            ),
            tenant_id="tenant-1",
            plugin_id="langgenius/google",
            plugin_unique_identifier=identifier,
        )
        monkeypatch.setattr(service_module.ToolManager, "get_plugin_provider", lambda *_args: controller)
        monkeypatch.setattr(
            service_module.PluginService, "is_plugin_verified", lambda _tenant, value: value == identifier
        )
        monkeypatch.setattr(service_module, "decrypt_system_params", json.loads)
        row = _persist_system_oauth_client(repository_session)
        row.encrypted_oauth_params = json.dumps({"client_secret": "first-test-secret"})
        repository_session.commit()
        first = BuiltinToolManageService.get_oauth_client("tenant-1", "google")
        assert first is not None
        assert first.plugin_unique_identifier == identifier

        row.encrypted_oauth_params = json.dumps({"client_secret": "rotated-test-secret"})
        repository_session.commit()
        second = BuiltinToolManageService.get_oauth_client("tenant-1", "google")
        assert second is not None
        assert second.credentials == {"client_secret": "rotated-test-secret"}

        replacement_identifier = f"langgenius/google:2.0.0@{'b' * 32}"

        def replace_during_verification(_tenant: str, value: str) -> bool:
            controller.plugin_unique_identifier = replacement_identifier
            return value == identifier

        monkeypatch.setattr(service_module.PluginService, "is_plugin_verified", replace_during_verification)
        third = BuiltinToolManageService.get_oauth_client("tenant-1", "google")
        assert third is not None
        assert third.plugin_unique_identifier == identifier
        assert controller.plugin_unique_identifier == replacement_identifier
        assert BuiltinToolManageService.get_oauth_client("tenant-1", "google") is None
        requests: list[httpx.Request] = []

        def handle(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(
                200, text='data: {"code":0,"message":"","data":{"authorization_url":"https://example.com"}}'
            )

        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            monkeypatch.setattr(client_module, "_httpx_client", client)
            for config in (first, second, third):
                OAuthHandler().get_authorization_url(
                    "tenant-1",
                    "user",
                    "langgenius/google",
                    "google",
                    "https://example.com/callback",
                    config.credentials,
                    plugin_unique_identifier=config.plugin_unique_identifier,
                )

        assert [request.headers["X-Plugin-Unique-Identifier"] for request in requests] == [
            identifier,
            identifier,
            identifier,
        ]
        assert [json.loads(request.content)["data"]["system_credentials"] for request in requests] == [
            {"client_secret": "first-test-secret"},
            {"client_secret": "rotated-test-secret"},
            {"client_secret": "rotated-test-secret"},
        ]

    def test_returns_tenant_client_params_when_exists(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
    ) -> None:
        _persist_tenant_oauth_client(repository_session)
        controller = MagicMock()
        controller.plugin_unique_identifier = "langgenius/google:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        controller.get_oauth_client_schema.return_value = list[object]()
        monkeypatch.setattr(service_module.ToolManager, "get_plugin_provider", MagicMock(return_value=controller))
        encrypter = MagicMock()
        encrypter.decrypt.return_value = {"client_id": "id", "client_secret": "secret"}
        monkeypatch.setattr(
            service_module, "create_provider_encrypter", MagicMock(return_value=(encrypter, MagicMock()))
        )

        result = BuiltinToolManageService.get_oauth_client("tenant-1", "google")

        assert result is not None
        assert result.credentials == {"client_id": "id", "client_secret": "secret"}
        encrypter.decrypt.assert_called_once_with({"encrypted": "data"})

    def test_falls_back_to_system_client(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
    ) -> None:
        _persist_system_oauth_client(repository_session)
        controller = MagicMock()
        controller.plugin_unique_identifier = "langgenius/google:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        controller.get_oauth_client_schema.return_value = list[object]()
        monkeypatch.setattr(service_module.ToolManager, "get_plugin_provider", MagicMock(return_value=controller))
        monkeypatch.setattr(
            service_module, "create_provider_encrypter", MagicMock(return_value=(MagicMock(), MagicMock()))
        )
        monkeypatch.setattr(service_module.PluginService, "is_plugin_verified", lambda *_args: True)
        decrypt = MagicMock(return_value={"sys_key": "sys_val"})
        monkeypatch.setattr(service_module, "decrypt_system_params", decrypt)

        result = BuiltinToolManageService.get_oauth_client("tenant-1", "google")

        assert result is not None
        assert result.credentials == {"sys_key": "sys_val"}
        decrypt.assert_called_once_with("enc")


class TestSaveCustomOauthClientParams:
    def test_returns_early_when_no_params(self) -> None:
        result = BuiltinToolManageService.save_custom_oauth_client_params("t", "p")
        assert result == {"result": "success"}

    def test_raises_when_provider_not_found(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=None))

        with pytest.raises((ValueError, Exception), match="not found|Provider"):
            BuiltinToolManageService.save_custom_oauth_client_params("t", "p", enable_oauth_custom_client=True)


_SECRET_SCHEMA = [
    ProviderConfig(name="api_key", type=ProviderConfigType.SECRET_INPUT, required=True),
    ProviderConfig(name="token", type=ProviderConfigType.SECRET_INPUT),
    ProviderConfig(name="region", type=ProviderConfigType.TEXT_INPUT),
]
_STORED_SECRETS = {"api_key": "stored-api-key", "token": "stored-token", "region": "us"}
_SECRET_UPDATE_CASES = [
    pytest.param({"region": "eu"}, {}, {**_STORED_SECRETS, "region": "eu"}, id="keep"),
    pytest.param({"region": "eu"}, {"token": "new"}, {**_STORED_SECRETS, "region": "eu", "token": "new"}, id="set"),
    pytest.param({"region": "eu"}, {"token": None}, {"api_key": "stored-api-key", "region": "eu"}, id="clear"),
    pytest.param(
        {"api_key": "[__HIDDEN__]", "token": "typed", "region": "eu"},
        None,
        {"api_key": "stored-api-key", "token": "typed", "region": "eu"},
        id="legacy-hidden",
    ),
]


class _StoredCredentialsCache:
    """Serve the stored credentials as already decrypted, so no tenant key is needed."""

    def __init__(self) -> None:
        self.deleted = False

    def get(self) -> dict[str, object] | None:
        return dict(_STORED_SECRETS)

    def set(self, config: dict[str, object]) -> None:
        assert config == _STORED_SECRETS

    def delete(self) -> None:
        self.deleted = True


def _stored_encrypter(*, masked: bool) -> ProviderConfigEncrypter:
    """Decrypt to ``_STORED_SECRETS``; encrypt and mask secrets only when ``masked`` declares the schema."""
    return ProviderConfigEncrypter(
        tenant_id="tenant-1",
        config=[field.to_basic_provider_config() for field in _SECRET_SCHEMA] if masked else [],
        provider_config_cache=_StoredCredentialsCache(),
    )


def _plugin_entity(**schemas: object) -> ToolProviderEntityWithPlugin:
    return ToolProviderEntityWithPlugin.model_validate(
        {
            "identity": ToolProviderIdentity(
                author="test",
                name="google",
                label=I18nObject(en_US="Google"),
                description=I18nObject(en_US="Google"),
                icon="icon.svg",
            ),
            "plugin_id": "langgenius/google",
            "tools": [],
            **schemas,
        }
    )


class _RecordingPluginController(PluginToolProviderController):
    """A real plugin declaration whose provider validation is recorded instead of dispatched."""

    def __init__(self, **schemas: object) -> None:
        super().__init__(
            entity=_plugin_entity(**schemas),
            tenant_id="tenant-1",
            plugin_id="langgenius/google",
            plugin_unique_identifier=f"langgenius/google:1.0.0@{'a' * 32}",
        )
        self.validated: list[dict[str, object]] = []

    @override
    def _validate_credentials(self, user_id: str, credentials: Mapping[str, object]) -> None:
        assert user_id == "u"
        self.validated.append(dict(credentials))


def _use_controller(monkeypatch: pytest.MonkeyPatch, controller: PluginToolProviderController) -> None:
    monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", lambda *_args: controller)


def _use_tool_encrypter(monkeypatch: pytest.MonkeyPatch, encrypter: ProviderConfigEncrypter) -> None:
    monkeypatch.setattr(
        BuiltinToolManageService, "create_tool_encrypter", lambda *_args: (encrypter, encrypter.provider_config_cache)
    )


def _use_provider_encrypter(monkeypatch: pytest.MonkeyPatch) -> None:
    encrypter = _stored_encrypter(masked=False)
    monkeypatch.setattr(
        service_module, "create_provider_encrypter", lambda **_kwargs: (encrypter, encrypter.provider_config_cache)
    )


class TestBuiltinToolSecretUpdates:
    @pytest.mark.parametrize(("values", "secret_updates", "expected"), _SECRET_UPDATE_CASES)
    def test_update_merges_secret_updates_with_stored_credentials(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
        values: dict[str, str],
        secret_updates: dict[str, str | None] | None,
        expected: dict[str, str],
    ) -> None:
        _persist_provider(repository_session, credentials=_STORED_SECRETS)
        controller = _RecordingPluginController(credentials_schema=_SECRET_SCHEMA)
        _use_controller(monkeypatch, controller)
        _use_tool_encrypter(monkeypatch, _stored_encrypter(masked=False))

        BuiltinToolManageService.update_builtin_tool_provider(
            "u", "tenant-1", "google", "cred-1", credentials=values, secret_updates=secret_updates
        )

        assert controller.validated == [expected]
        repository_session.expire_all()
        provider = repository_session.get(BuiltinToolProvider, "cred-1")
        assert provider is not None
        assert provider.credentials == expected

    def test_update_rejects_clearing_a_required_secret_without_saving(
        self, monkeypatch: pytest.MonkeyPatch, repository_session: Session
    ) -> None:
        _persist_provider(repository_session, credentials=_STORED_SECRETS)
        controller = _RecordingPluginController(credentials_schema=_SECRET_SCHEMA)
        _use_controller(monkeypatch, controller)
        _use_tool_encrypter(monkeypatch, _stored_encrypter(masked=False))

        with pytest.raises(service_module.CredentialSecretUpdateError, match="api_key"):
            BuiltinToolManageService.update_builtin_tool_provider(
                "u", "tenant-1", "google", "cred-1", credentials={"region": "eu"}, secret_updates={"api_key": None}
            )

        assert controller.validated == []
        repository_session.expire_all()
        provider = repository_session.get(BuiltinToolProvider, "cred-1")
        assert provider is not None
        assert provider.credentials == _STORED_SECRETS

    def test_credentials_list_describes_secrets(
        self, monkeypatch: pytest.MonkeyPatch, repository_session: Session
    ) -> None:
        _persist_provider(repository_session, credentials=_STORED_SECRETS)
        _use_controller(monkeypatch, _RecordingPluginController(credentials_schema=_SECRET_SCHEMA))
        _use_tool_encrypter(monkeypatch, _stored_encrypter(masked=True))

        [credential] = BuiltinToolManageService.get_builtin_tool_provider_credentials(
            "tenant-1",
            "google",
            credential_query=CredentialQueryRepository(
                session_factory=sessionmaker(bind=repository_session.get_bind(), expire_on_commit=False)
            ),
        )

        assert credential.secrets == {
            "api_key": SecretState(configured=True, hint="-key"),
            "token": SecretState(configured=True, hint="oken"),
        }
        assert "stored-api-key" not in credential.model_dump_json()

    @pytest.mark.parametrize(("values", "secret_updates", "expected"), _SECRET_UPDATE_CASES)
    def test_oauth_client_save_merges_secret_updates(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
        values: dict[str, str],
        secret_updates: dict[str, str | None] | None,
        expected: dict[str, str],
    ) -> None:
        _persist_tenant_oauth_client(repository_session, encrypted_params=json.dumps(_STORED_SECRETS))
        _use_controller(monkeypatch, _RecordingPluginController(oauth_schema=OAuthSchema(client_schema=_SECRET_SCHEMA)))
        _use_provider_encrypter(monkeypatch)

        BuiltinToolManageService.save_custom_oauth_client_params(
            "tenant-1", "langgenius/google/google", client_params=values, secret_updates=secret_updates
        )

        repository_session.expire_all()
        client = repository_session.scalar(select(ToolOAuthTenantClient))
        assert client is not None
        assert client.oauth_params == expected

    def test_oauth_client_save_rejects_clearing_a_required_secret(
        self, monkeypatch: pytest.MonkeyPatch, repository_session: Session
    ) -> None:
        _persist_tenant_oauth_client(repository_session, encrypted_params=json.dumps(_STORED_SECRETS))
        _use_controller(monkeypatch, _RecordingPluginController(oauth_schema=OAuthSchema(client_schema=_SECRET_SCHEMA)))
        _use_provider_encrypter(monkeypatch)

        with pytest.raises(service_module.CredentialSecretUpdateError, match="api_key"):
            BuiltinToolManageService.save_custom_oauth_client_params(
                "tenant-1", "langgenius/google/google", client_params={}, secret_updates={"api_key": None}
            )

        repository_session.expire_all()
        client = repository_session.scalar(select(ToolOAuthTenantClient))
        assert client is not None
        assert client.oauth_params == _STORED_SECRETS


class TestBuiltinToolSecretCreation:
    def test_add_saves_the_patched_secret_with_the_non_secret_values(
        self, monkeypatch: pytest.MonkeyPatch, repository_session: Session
    ) -> None:
        controller = _RecordingPluginController(credentials_schema=_SECRET_SCHEMA)
        _use_controller(monkeypatch, controller)
        _use_provider_encrypter(monkeypatch)

        result = BuiltinToolManageService.add_builtin_tool_provider(
            user_id="u",
            api_type=CredentialType.API_KEY,
            tenant_id="tenant-1",
            provider="google",
            credentials={"region": "eu"},
            secret_updates={"api_key": "new-api-key"},
        )

        assert controller.validated == [{"region": "eu", "api_key": "new-api-key"}]
        provider = repository_session.get(BuiltinToolProvider, result["id"])
        assert provider is not None
        assert provider.credentials == {"region": "eu", "api_key": "new-api-key"}

    def test_add_reports_a_missing_required_secret_as_a_secret_update_error(
        self, monkeypatch: pytest.MonkeyPatch, repository_session: Session
    ) -> None:
        controller = _RecordingPluginController(credentials_schema=_SECRET_SCHEMA)
        _use_controller(monkeypatch, controller)
        _use_provider_encrypter(monkeypatch)

        with pytest.raises(service_module.CredentialSecretUpdateError, match="api_key"):
            BuiltinToolManageService.add_builtin_tool_provider(
                user_id="u",
                api_type=CredentialType.API_KEY,
                tenant_id="tenant-1",
                provider="google",
                credentials={"region": "eu"},
                secret_updates={},
            )

        assert controller.validated == []
        assert repository_session.scalar(select(BuiltinToolProvider)) is None

    def test_oauth_client_schema_masks_and_describes_saved_client_secrets(
        self, monkeypatch: pytest.MonkeyPatch, repository_session: Session
    ) -> None:
        _persist_tenant_oauth_client(repository_session, encrypted_params=json.dumps(_STORED_SECRETS))
        _use_controller(monkeypatch, _RecordingPluginController(oauth_schema=OAuthSchema(client_schema=_SECRET_SCHEMA)))
        encrypter = _stored_encrypter(masked=True)
        monkeypatch.setattr(
            service_module, "create_provider_encrypter", lambda **_kwargs: (encrypter, encrypter.provider_config_cache)
        )
        monkeypatch.setattr(service_module.PluginService, "is_plugin_verified", lambda *_args: False)

        result = BuiltinToolManageService.get_builtin_tool_provider_oauth_client_schema(
            "tenant-1", "langgenius/google/google"
        )

        assert result["client_secrets"] == {
            "api_key": SecretState(configured=True, hint="-key"),
            "token": SecretState(configured=True, hint="oken"),
        }
        assert result["client_params"] == {"api_key": "st**********ey", "token": "st********en", "region": "us"}


class TestGetCustomOauthClientParams:
    def test_returns_empty_when_none(self, repository_session: Session) -> None:
        _persist_tenant_oauth_client(repository_session, tenant_id="other-tenant")

        result = BuiltinToolManageService.get_custom_oauth_client_params("tenant-1", "google")

        assert result == {}


class TestGetBuiltinToolProviderCredentialInfo:
    def test_returns_credential_info(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
    ) -> None:
        controller = MagicMock()
        controller.get_supported_credential_types.return_value = ["api-key"]
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=controller))
        monkeypatch.setattr(
            BuiltinToolManageService,
            "get_builtin_tool_provider_credentials",
            MagicMock(return_value=[]),
        )
        monkeypatch.setattr(
            BuiltinToolManageService,
            "is_oauth_custom_client_enabled",
            MagicMock(return_value=False),
        )

        result = BuiltinToolManageService.get_builtin_tool_provider_credential_info(
            "tenant-1",
            "google",
            credential_query=CredentialQueryRepository(
                session_factory=sessionmaker(bind=repository_session.get_bind(), expire_on_commit=False)
            ),
        )

        assert result.credentials == []
        assert result.supported_credential_types == ["api-key"]
        assert result.is_oauth_custom_client_enabled is False


class TestGetBuiltinToolProviderCredentials:
    def test_returns_empty_when_no_providers(self, repository_session: Session) -> None:
        _persist_provider(repository_session, credential_id="other", tenant_id="other-tenant")

        result = BuiltinToolManageService.get_builtin_tool_provider_credentials(
            "tenant-1",
            "google",
            credential_query=CredentialQueryRepository(
                session_factory=sessionmaker(bind=repository_session.get_bind(), expire_on_commit=False)
            ),
        )

        assert result == []

    def test_returns_tenant_scoped_credential_entities(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
    ) -> None:
        _persist_provider(repository_session, is_default=False)
        _persist_provider(repository_session, credential_id="other", tenant_id="other-tenant")
        controller = MagicMock()
        monkeypatch.setattr(service_module.ToolManager, "get_builtin_provider", MagicMock(return_value=controller))
        encrypter = MagicMock()
        encrypter.decrypt.return_value = {"key": "decrypted"}
        encrypter.mask_plugin_credentials.return_value = {"key": "***"}
        monkeypatch.setattr(
            BuiltinToolManageService,
            "create_tool_encrypter",
            MagicMock(return_value=(encrypter, MagicMock())),
        )

        result = BuiltinToolManageService.get_builtin_tool_provider_credentials(
            "tenant-1",
            "google",
            credential_query=CredentialQueryRepository(
                session_factory=sessionmaker(bind=repository_session.get_bind(), expire_on_commit=False)
            ),
        )

        assert len(result) == 1
        assert result[0].id == "cred-1"
        assert result[0].credentials == {"key": "***"}
        assert result[0].is_default is True
        repository_session.expire_all()
        stored = repository_session.get(BuiltinToolProvider, "cred-1")
        assert stored is not None
        assert stored.is_default is False


class TestGetBuiltinProvider:
    def test_returns_none_when_not_found(self, repository_session: Session) -> None:
        assert BuiltinToolManageService.get_builtin_provider("google", "tenant-1") is None

    def test_returns_langgenius_provider_for_matching_tenant(self, repository_session: Session) -> None:
        _persist_provider(repository_session, tenant_id="tenant-1", provider="google")
        _persist_provider(repository_session, credential_id="other", tenant_id="tenant-2", provider="google")

        result = BuiltinToolManageService.get_builtin_provider("google", "tenant-1")

        assert result is not None
        assert result.id == "cred-1"
        assert result.provider == "langgenius/google/google"

    def test_returns_non_langgenius_provider(self, repository_session: Session) -> None:
        full_provider = "third-party/custom/custom-tool"
        _persist_provider(repository_session, provider=full_provider)

        result = BuiltinToolManageService.get_builtin_provider(full_provider, "tenant-1")

        assert result is not None
        assert result.id == "cred-1"
        assert result.provider == full_provider

    def test_falls_back_on_provider_id_parse_exception(
        self,
        monkeypatch: pytest.MonkeyPatch,
        repository_session: Session,
    ) -> None:
        _persist_provider(repository_session, provider="old-provider")
        monkeypatch.setattr(service_module, "ToolProviderID", MagicMock(side_effect=Exception("parse error")))

        result = BuiltinToolManageService.get_builtin_provider("old-provider", "tenant-1")

        assert result is not None
        assert result.id == "cred-1"

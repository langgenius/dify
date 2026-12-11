"""Dynamic options fetched for an edited subscription merge secret patches with stored credentials."""

from collections.abc import Mapping, Sequence

import pytest

from constants import HIDDEN_VALUE
from core.entities.provider_entities import ProviderConfig, ProviderConfigType
from core.helper.provider_encryption import ProviderConfigEncrypter
from core.plugin.entities.parameters import PluginParameterOption
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.entities.common_entities import I18nObject
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.trigger.entities.entities import SubscriptionConstructor, TriggerProviderEntity, TriggerProviderIdentity
from models.enums import PermissionEnum
from models.provider_ids import TriggerProviderID
from services.credentials.query import ToolCredentialSnapshot
from services.credentials.secret_credentials import RequiredSecretClearedError, SecretUpdatesNotSupportedError
from services.plugin import plugin_parameter_service as service_module
from services.plugin.plugin_parameter_service import PluginParameterService
from services.trigger.builder_entities import SubscriptionBuilder
from services.trigger.plugin_provider import PluginTriggerProvider
from services.trigger.subscription_service import TriggerSubscriptionSnapshot

SCHEMA = [
    ProviderConfig(name="api_key", type=ProviderConfigType.SECRET_INPUT, required=True),
    ProviderConfig(name="token", type=ProviderConfigType.SECRET_INPUT),
    ProviderConfig(name="region", type=ProviderConfigType.TEXT_INPUT),
]
STORED = {"api_key": "stored-api-key", "token": "stored-token", "region": "us"}
OPTION = PluginParameterOption(value="repo", label=I18nObject(en_US="repo"))


class _Credentials:
    def get_tool(self, *, workspace_id: str, provider: str, credential_id: str | None) -> ToolCredentialSnapshot | None:
        raise AssertionError("Trigger options never read tool credentials")


class _Subscriptions:
    def __init__(self, credential_type: CredentialType) -> None:
        self.credential_type = credential_type

    def get_for_provider(
        self, *, tenant_id: str, provider_id: TriggerProviderID, subscription_id: str | None
    ) -> TriggerSubscriptionSnapshot | None:
        if subscription_id != "subscription-1":
            return None
        return TriggerSubscriptionSnapshot(
            id="subscription-1",
            name="subscription",
            tenant_id=tenant_id,
            user_id="user-1",
            provider_id=str(provider_id),
            endpoint_id="endpoint-1",
            credential_type=self.credential_type,
            parameters={},
            properties={},
            credentials={"encrypted": "stored"},
            credential_expires_at=-1,
            expires_at=-1,
            visibility=PermissionEnum.ALL_TEAM,
        )


class _Builders:
    def get_subscription_builder(
        self, *, tenant_id: str, user_id: str, provider_id: TriggerProviderID, subscription_builder_id: str
    ) -> SubscriptionBuilder | None:
        raise AssertionError("Options with credentials never read builders")


class _Plugins:
    def __init__(self) -> None:
        self.trigger = PluginTriggerProvider(
            entity=TriggerProviderEntity(
                identity=TriggerProviderIdentity(
                    author="Dify",
                    name="github",
                    label=I18nObject(en_US="GitHub"),
                    description=I18nObject(en_US="GitHub trigger"),
                ),
                subscription_constructor=SubscriptionConstructor(credentials_schema=SCHEMA),
            ),
            plugin_id="langgenius/github",
            plugin_unique_identifier="langgenius/github:1.0.0@test",
            provider_id=TriggerProviderID("langgenius/github/github"),
            tenant_id="tenant-1",
        )
        self.fetched: list[Mapping[str, object]] = []

    def get_tool_provider(self, *, tenant_id: str, provider: str) -> PluginToolProviderController:
        raise AssertionError("Trigger options never read tool providers")

    def get_trigger_provider(self, *, tenant_id: str, provider_id: TriggerProviderID) -> PluginTriggerProvider:
        return self.trigger

    def fetch_options(
        self,
        *,
        tenant_id: str,
        user_id: str,
        plugin_id: str,
        provider: str,
        action: str,
        parameter: str,
        credentials: Mapping[str, object],
        credential_type: str,
        plugin_unique_identifier: str,
    ) -> Sequence[PluginParameterOption]:
        self.fetched.append(credentials)
        return [OPTION]


class _StoredCredentialsCache:
    """Serve the subscription's stored credentials as already decrypted."""

    def get(self) -> dict[str, object] | None:
        return dict(STORED)

    def set(self, config: dict[str, object]) -> None:
        assert config == STORED

    def delete(self) -> None:
        raise AssertionError("Option lookups never invalidate stored credentials")


@pytest.fixture
def plugins(monkeypatch: pytest.MonkeyPatch) -> _Plugins:
    cache = _StoredCredentialsCache()
    encrypter = ProviderConfigEncrypter(tenant_id="tenant-1", config=[], provider_config_cache=cache)
    monkeypatch.setattr(service_module, "create_trigger_provider_encrypter", lambda **_kwargs: (encrypter, cache))
    return _Plugins()


def _fetch(
    plugins: _Plugins,
    values: Mapping[str, object],
    secret_updates: Mapping[str, str | None] | None,
    credential_type: CredentialType = CredentialType.API_KEY,
) -> Sequence[PluginParameterOption]:
    service = PluginParameterService(
        credentials=_Credentials(),
        subscriptions=_Subscriptions(credential_type),
        builders=_Builders(),
        plugins=plugins,
    )
    return service.get_dynamic_select_options_with_credentials(
        tenant_id="tenant-1",
        user_id="user-1",
        plugin_id="langgenius/github",
        provider="github",
        action="provider",
        parameter="repository",
        credential_id="subscription-1",
        credentials=values,
        secret_updates=secret_updates,
    )


@pytest.mark.parametrize(
    ("values", "secret_updates", "expected"),
    [
        pytest.param({"region": "eu"}, {}, {**STORED, "region": "eu"}, id="keep"),
        pytest.param({"region": "eu"}, {"token": "new"}, {**STORED, "region": "eu", "token": "new"}, id="set"),
        pytest.param({"region": "eu"}, {"token": None}, {"api_key": "stored-api-key", "region": "eu"}, id="clear"),
        pytest.param(
            {"api_key": HIDDEN_VALUE, "token": "typed", "region": "eu", "unknown": HIDDEN_VALUE},
            None,
            {"api_key": "stored-api-key", "token": "typed", "region": "eu", "unknown": None},
            id="legacy-hidden",
        ),
    ],
)
def test_options_use_credentials_merged_with_the_subscription(
    plugins: _Plugins, values: dict[str, str], secret_updates: dict[str, str | None] | None, expected: dict[str, str]
) -> None:
    assert _fetch(plugins, values, secret_updates) == [OPTION]
    assert plugins.fetched == [expected]


def test_options_reject_clearing_a_required_secret(plugins: _Plugins) -> None:
    with pytest.raises(RequiredSecretClearedError, match="api_key"):
        _fetch(plugins, {"region": "eu"}, {"api_key": None})

    assert plugins.fetched == []


def test_options_reject_secret_updates_for_oauth_subscriptions(plugins: _Plugins) -> None:
    with pytest.raises(SecretUpdatesNotSupportedError, match="oauth2"):
        _fetch(plugins, {}, {}, credential_type=CredentialType.OAUTH2)

    assert plugins.fetched == []

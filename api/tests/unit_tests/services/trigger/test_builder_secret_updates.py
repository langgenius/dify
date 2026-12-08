"""Subscription builders merge secret patches with the credentials they already hold."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from typing import override

import pytest

from constants import HIDDEN_VALUE
from core.entities.provider_entities import ProviderConfig, ProviderConfigType, SecretState
from core.plugin.entities.plugin_daemon import CredentialType
from core.tools.entities.common_entities import I18nObject
from core.trigger.entities.entities import (
    Subscription,
    SubscriptionConstructor,
    TriggerProviderEntity,
    TriggerProviderIdentity,
)
from models.provider_ids import TriggerProviderID
from services.credentials.secret_credentials import RequiredSecretClearedError, SecretUpdatesNotSupportedError
from services.trigger.builder_entities import RequestLog, SubscriptionBuilder, SubscriptionBuilderUpdater
from services.trigger.plugin_provider import PluginTriggerProvider
from services.trigger.trigger_subscription_builder_service import TriggerSubscriptionBuilderService

PROVIDER_ID = TriggerProviderID("langgenius/github/github")
SCHEMA = [
    ProviderConfig(name="api_key", type=ProviderConfigType.SECRET_INPUT, required=True),
    ProviderConfig(name="token", type=ProviderConfigType.SECRET_INPUT),
    ProviderConfig(name="region", type=ProviderConfigType.TEXT_INPUT),
]
STORED = {"api_key": "stored-api-key", "token": "stored-token", "region": "us"}


class _Builders:
    def __init__(self, builder: SubscriptionBuilder) -> None:
        self.builder = builder

    def get(self, *, subscription_id: str) -> SubscriptionBuilder | None:
        return self.builder if subscription_id == self.builder.id else None

    def save(self, *, builder: SubscriptionBuilder) -> None:
        self.builder = builder

    def delete(self, *, subscription_id: str) -> None:
        raise AssertionError(f"Verification never deletes builder {subscription_id}")

    @contextmanager
    def lock(self, *, subscription_id: str) -> Generator[None]:
        assert subscription_id == self.builder.id
        yield

    def list_logs(self, *, endpoint_id: str) -> list[RequestLog]:
        raise AssertionError(f"Verification never lists logs for {endpoint_id}")

    def append_log(self, *, log: RequestLog) -> None:
        raise AssertionError(f"Verification never logs {log.id}")


class _RecordingTriggerProvider(PluginTriggerProvider):
    """A real provider declaration whose credential validation is recorded instead of sent to a plugin."""

    def __init__(self) -> None:
        super().__init__(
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
            provider_id=PROVIDER_ID,
            tenant_id="tenant-1",
        )
        self.validated: list[Mapping[str, object]] = []

    @override
    def validate_credentials(self, user_id: str, credentials: Mapping[str, object]) -> None:
        assert user_id == "user-1"
        self.validated.append(credentials)


def _unexpected_subscribe(**kwargs: object) -> Subscription:
    raise AssertionError(f"Verification never subscribes: {kwargs}")


def _unexpected_create(**kwargs: object) -> Mapping[str, object]:
    raise AssertionError(f"Verification never creates subscriptions: {kwargs}")


def _service(
    credential_type: CredentialType = CredentialType.API_KEY,
) -> tuple[TriggerSubscriptionBuilderService, _Builders, _RecordingTriggerProvider]:
    builders = _Builders(
        SubscriptionBuilder(
            id="builder-1",
            tenant_id="tenant-1",
            user_id="user-1",
            provider_id=str(PROVIDER_ID),
            endpoint_id="builder-1",
            parameters={},
            properties={},
            credentials=dict(STORED),
            credential_type=credential_type,
            expires_at=-1,
        )
    )
    provider = _RecordingTriggerProvider()
    service = TriggerSubscriptionBuilderService(
        builders=builders,
        get_provider=lambda **_: provider,
        subscribe=_unexpected_subscribe,
        create_subscription=_unexpected_create,
    )
    return service, builders, provider


@pytest.mark.parametrize(
    ("values", "secret_updates", "expected"),
    [
        pytest.param({"region": "eu"}, {}, {**STORED, "region": "eu"}, id="keep"),
        pytest.param({"region": "eu"}, {"token": "new"}, {**STORED, "region": "eu", "token": "new"}, id="set"),
        pytest.param({"region": "eu"}, {"token": None}, {"api_key": "stored-api-key", "region": "eu"}, id="clear"),
        # Builders never resolved [__HIDDEN__]; the legacy request still replaces credentials as sent.
        pytest.param(
            {"api_key": HIDDEN_VALUE, "region": "eu"},
            None,
            {"api_key": HIDDEN_VALUE, "region": "eu"},
            id="legacy-replace",
        ),
    ],
)
def test_verify_merges_secret_updates_into_builder_credentials(
    values: dict[str, str], secret_updates: dict[str, str | None] | None, expected: dict[str, str]
) -> None:
    service, builders, provider = _service()

    result = service.update_and_verify_builder(
        tenant_id="tenant-1",
        user_id="user-1",
        provider_id=PROVIDER_ID,
        subscription_builder_id="builder-1",
        subscription_builder_updater=SubscriptionBuilderUpdater(credentials=values, secret_updates=secret_updates),
    )

    assert result == {"verified": True}
    assert provider.validated == [expected]
    assert builders.builder.credentials == expected


def test_verify_rejects_clearing_a_required_secret_without_changing_the_builder() -> None:
    service, builders, provider = _service()

    with pytest.raises(RequiredSecretClearedError, match="api_key"):
        service.update_and_verify_builder(
            tenant_id="tenant-1",
            user_id="user-1",
            provider_id=PROVIDER_ID,
            subscription_builder_id="builder-1",
            subscription_builder_updater=SubscriptionBuilderUpdater(
                credentials={"region": "eu"}, secret_updates={"api_key": None}
            ),
        )

    assert provider.validated == []
    assert builders.builder.credentials == STORED


def test_verify_rejects_secret_updates_for_oauth_drafts_without_changing_the_builder() -> None:
    service, builders, provider = _service(CredentialType.OAUTH2)

    with pytest.raises(SecretUpdatesNotSupportedError, match="oauth2"):
        service.update_and_verify_builder(
            tenant_id="tenant-1",
            user_id="user-1",
            provider_id=PROVIDER_ID,
            subscription_builder_id="builder-1",
            subscription_builder_updater=SubscriptionBuilderUpdater(credentials={}, secret_updates={}),
        )

    assert provider.validated == []
    assert builders.builder.credentials == STORED


def test_builder_entity_describes_secrets() -> None:
    service, builders, provider = _service()

    entity = service.builder_to_api_entity(controller=provider, entity=builders.builder)

    assert entity.secrets == {
        "api_key": SecretState(configured=True, hint="-key"),
        "token": SecretState(configured=True, hint="oken"),
    }
    assert "stored-api-key" not in entity.model_dump_json()

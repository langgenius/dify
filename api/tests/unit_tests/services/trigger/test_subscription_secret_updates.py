"""Subscription updates and verification merge secret patches with stored credentials."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from typing import overload

import pytest

from constants import HIDDEN_VALUE
from core.entities.provider_entities import BasicProviderConfig, ProviderConfig, ProviderConfigType
from core.plugin.entities.plugin_daemon import CredentialType
from core.trigger.entities.entities import Subscription, UnsubscribeResult
from models.enums import PermissionEnum
from models.provider_ids import TriggerProviderID
from services.credentials.secret_credentials import RequiredSecretClearedError, SecretUpdatesNotSupportedError
from services.trigger.subscription_query_service import TriggerSubscriptionSchemas
from services.trigger.subscription_service import TriggerSubscriptionService, TriggerSubscriptionSnapshot

SCHEMA: list[BasicProviderConfig] = [
    ProviderConfig(name="api_key", type=ProviderConfigType.SECRET_INPUT, required=True),
    ProviderConfig(name="token", type=ProviderConfigType.SECRET_INPUT),
    ProviderConfig(name="region", type=ProviderConfigType.TEXT_INPUT),
]
STORED = {"api_key": "stored-api-key", "token": "stored-token", "region": "us"}
CASES = [
    pytest.param({"region": "eu"}, {}, {**STORED, "region": "eu"}, id="keep"),
    pytest.param({"region": "eu"}, {"token": "new"}, {**STORED, "region": "eu", "token": "new"}, id="set"),
    pytest.param({"region": "eu"}, {"token": None}, {"api_key": "stored-api-key", "region": "eu"}, id="clear"),
    pytest.param(
        {"api_key": HIDDEN_VALUE, "token": "typed", "region": "eu"},
        None,
        {"api_key": "stored-api-key", "token": "typed", "region": "eu"},
        id="legacy-hidden",
    ),
]


TENANT_ID = "tenant-1"
PROVIDER_ID = TriggerProviderID("langgenius/github/github")


def _assert_owner(tenant_id: str, provider_id: TriggerProviderID) -> None:
    assert (tenant_id, str(provider_id)) == (TENANT_ID, str(PROVIDER_ID))


class _Store:
    def __init__(self, snapshot: TriggerSubscriptionSnapshot) -> None:
        self.snapshot = snapshot

    def get(self, *, tenant_id: str, subscription_id: str) -> TriggerSubscriptionSnapshot | None:
        return self.snapshot if (tenant_id, subscription_id) == (self.snapshot.tenant_id, self.snapshot.id) else None

    def create(self, *, subscription: TriggerSubscriptionSnapshot, max_count: int) -> None:
        raise AssertionError(f"Updates never create subscription {subscription.id} (limit {max_count})")

    def update(self, *, expected: TriggerSubscriptionSnapshot, replacement: TriggerSubscriptionSnapshot) -> None:
        assert expected == self.snapshot
        self.snapshot = replacement

    def delete(self, *, expected: TriggerSubscriptionSnapshot) -> None:
        raise AssertionError(f"Updates never delete subscription {expected.id}")


class _Lease:
    def ensure_owned(self) -> None:
        return None


class _Locks:
    @contextmanager
    def for_provider(self, *, tenant_id: str, provider_id: TriggerProviderID) -> Generator[None]:
        _assert_owner(tenant_id, provider_id)
        yield

    @contextmanager
    def for_subscription(self, *, tenant_id: str, subscription_id: str) -> Generator[_Lease]:
        assert (tenant_id, subscription_id) == (TENANT_ID, "subscription-1")
        yield _Lease()


class _IdentityCipher:
    @overload
    def encrypt(self, data: Mapping[str, str]) -> Mapping[str, str]: ...

    @overload
    def encrypt(self, data: Mapping[str, object]) -> Mapping[str, object]: ...

    def encrypt(self, data: Mapping[str, object]) -> Mapping[str, object]:
        return dict(data)

    @overload
    def decrypt(self, data: Mapping[str, str]) -> Mapping[str, str]: ...

    @overload
    def decrypt(self, data: Mapping[str, object]) -> Mapping[str, object]: ...

    def decrypt(self, data: Mapping[str, object]) -> Mapping[str, object]:
        return dict(data)


class _Codec:
    def for_schema(self, *, tenant_id: str, schema: list[BasicProviderConfig]) -> _IdentityCipher:
        assert tenant_id == TENANT_ID
        assert schema == SCHEMA
        return _IdentityCipher()


class _Provider:
    def __init__(self) -> None:
        self.subscribed: list[Mapping[str, object]] = []
        self.validated: list[Mapping[str, object]] = []

    def get_schemas(
        self, *, tenant_id: str, provider_id: TriggerProviderID, credential_type: CredentialType
    ) -> TriggerSubscriptionSchemas:
        _assert_owner(tenant_id, provider_id)
        return TriggerSubscriptionSchemas(credentials={credential_type: SCHEMA}, properties=SCHEMA)

    def validate_credentials(
        self, *, tenant_id: str, provider_id: TriggerProviderID, user_id: str, credentials: Mapping[str, object]
    ) -> None:
        _assert_owner(tenant_id, provider_id)
        assert user_id == "user-1"
        self.validated.append(credentials)

    def unsubscribe(
        self,
        *,
        tenant_id: str,
        provider_id: TriggerProviderID,
        user_id: str,
        subscription: Subscription,
        credentials: Mapping[str, object],
        credential_type: CredentialType,
    ) -> UnsubscribeResult:
        _assert_owner(tenant_id, provider_id)
        assert user_id == "user-1"
        assert subscription.parameters == {"event": "push"}
        assert credentials == STORED
        assert credential_type == CredentialType.API_KEY
        return UnsubscribeResult(success=True)

    def subscribe(
        self,
        *,
        tenant_id: str,
        provider_id: TriggerProviderID,
        user_id: str,
        endpoint: str,
        parameters: Mapping[str, object],
        credentials: Mapping[str, object],
        credential_type: CredentialType,
    ) -> Subscription:
        _assert_owner(tenant_id, provider_id)
        assert user_id == "user-1"
        assert credential_type == CredentialType.API_KEY
        self.subscribed.append(credentials)
        return Subscription(expires_at=-1, endpoint=endpoint, parameters=parameters, properties={})


def _snapshot(credential_type: CredentialType) -> TriggerSubscriptionSnapshot:
    return TriggerSubscriptionSnapshot(
        id="subscription-1",
        name="subscription",
        tenant_id=TENANT_ID,
        user_id="user-1",
        provider_id=str(PROVIDER_ID),
        endpoint_id="endpoint-1",
        credential_type=credential_type,
        parameters={"event": "push"},
        properties=dict(STORED) if credential_type == CredentialType.UNAUTHORIZED else {},
        credentials=dict(STORED) if credential_type != CredentialType.UNAUTHORIZED else {},
        credential_expires_at=-1,
        expires_at=-1,
        visibility=PermissionEnum.ALL_TEAM,
    )


def _service(snapshot: TriggerSubscriptionSnapshot) -> tuple[TriggerSubscriptionService, _Store, _Provider]:
    store, provider = _Store(snapshot), _Provider()
    service = TriggerSubscriptionService(
        subscriptions=store,
        providers=provider,
        locks=_Locks(),
        codec=_Codec(),
        invalidate_cache=lambda **_: None,
    )
    return service, store, provider


@pytest.mark.parametrize(("values", "secret_updates", "expected"), CASES)
def test_update_rebuilds_with_merged_credentials(
    values: dict[str, str], secret_updates: dict[str, str | None] | None, expected: dict[str, str]
) -> None:
    service, store, provider = _service(_snapshot(CredentialType.API_KEY))

    service.update(
        tenant_id="tenant-1",
        subscription_id="subscription-1",
        name=None,
        credentials=values,
        parameters=None,
        properties=None,
        secret_updates=secret_updates,
    )

    assert provider.subscribed == [expected]
    assert store.snapshot.credentials == expected


def test_update_rejects_clearing_a_required_secret_before_provider_calls() -> None:
    snapshot = _snapshot(CredentialType.API_KEY)
    service, store, provider = _service(snapshot)

    with pytest.raises(RequiredSecretClearedError, match="api_key"):
        service.update(
            tenant_id="tenant-1",
            subscription_id="subscription-1",
            name=None,
            credentials={"region": "eu"},
            parameters=None,
            properties=None,
            secret_updates={"api_key": None},
        )

    assert provider.subscribed == []
    assert store.snapshot == snapshot


@pytest.mark.parametrize("credential_type", [CredentialType.OAUTH2, CredentialType.UNAUTHORIZED])
def test_update_rejects_secret_updates_for_non_api_key_subscriptions_before_provider_calls(
    credential_type: CredentialType,
) -> None:
    snapshot = _snapshot(credential_type)
    service, store, provider = _service(snapshot)

    with pytest.raises(SecretUpdatesNotSupportedError, match=credential_type.value):
        service.update(
            tenant_id="tenant-1",
            subscription_id="subscription-1",
            name=None,
            credentials={},
            parameters={"event": "push"},
            properties=None,
            secret_updates={},
        )

    assert provider.subscribed == []
    assert store.snapshot == snapshot


def test_secret_updates_alone_rebuild_instead_of_renaming() -> None:
    service, store, provider = _service(_snapshot(CredentialType.API_KEY))

    service.update(
        tenant_id="tenant-1",
        subscription_id="subscription-1",
        name="renamed",
        credentials={"region": "us"},
        parameters=None,
        properties=None,
        secret_updates={"token": "new"},
    )

    assert provider.subscribed == [{**STORED, "token": "new"}]
    assert store.snapshot.name == "renamed"


@pytest.mark.parametrize(("values", "secret_updates", "expected"), CASES)
def test_manual_subscription_properties_merge_property_secret_updates(
    values: dict[str, str], secret_updates: dict[str, str | None] | None, expected: dict[str, str]
) -> None:
    service, store, provider = _service(_snapshot(CredentialType.UNAUTHORIZED))

    service.update(
        tenant_id="tenant-1",
        subscription_id="subscription-1",
        name=None,
        credentials=None,
        parameters=None,
        properties=values,
        property_secret_updates=secret_updates,
    )

    assert provider.subscribed == []
    assert store.snapshot.properties == expected


@pytest.mark.parametrize(("values", "secret_updates", "expected"), CASES)
def test_verify_validates_merged_credentials_without_saving(
    values: dict[str, str], secret_updates: dict[str, str | None] | None, expected: dict[str, str]
) -> None:
    snapshot = _snapshot(CredentialType.API_KEY)
    service, store, provider = _service(snapshot)

    result = service.verify(
        tenant_id="tenant-1",
        user_id="user-1",
        provider_id=TriggerProviderID("langgenius/github/github"),
        subscription_id="subscription-1",
        credentials=values,
        secret_updates=secret_updates,
    )

    assert result == {"verified": True}
    assert provider.validated == [expected]
    assert store.snapshot == replace(snapshot)


def test_verify_rejects_clearing_a_required_secret() -> None:
    service, _, provider = _service(_snapshot(CredentialType.API_KEY))

    with pytest.raises(RequiredSecretClearedError):
        service.verify(
            tenant_id="tenant-1",
            user_id="user-1",
            provider_id=TriggerProviderID("langgenius/github/github"),
            subscription_id="subscription-1",
            credentials={"region": "eu"},
            secret_updates={"api_key": None},
        )

    assert provider.validated == []

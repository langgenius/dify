"""Unit tests for runtime credential inner API."""

import inspect
import json
from collections.abc import Mapping
from unittest.mock import patch

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import UnprocessableEntity

from controllers.inner_api.runtime_credentials import (
    EnterpriseRuntimeCredentialsResolve,
    InnerRuntimeCredentialsResolvePayload,
)
from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations
from core.entities.provider_entities import (
    BasicProviderConfig,
    CustomConfiguration,
    ProviderConfig,
    SystemConfiguration,
)
from core.helper.provider_encryption import ProviderConfigCache
from enums.credentials import CredentialType
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    CredentialFormSchema,
    FormType,
    ProviderCredentialSchema,
    ProviderEntity,
)
from models.provider import ProviderCredential, ProviderType
from models.tools import BuiltinToolProvider
from tests.helpers.unit.config_override import config_overrides_context


class _StubToolProviderController:
    def __init__(self, schemas: list[ProviderConfig]) -> None:
        self._schemas = schemas
        self.requested_credential_types: list[CredentialType | str] = []

    def get_credentials_schema_by_type(self, credential_type: CredentialType | str) -> list[ProviderConfig]:
        self.requested_credential_types.append(credential_type)
        return self._schemas


class _RecordingProviderEncrypter:
    def __init__(self, decrypted: dict[str, str]) -> None:
        self._decrypted = decrypted
        self.received: list[dict[str, object]] = []

    def decrypt(self, data: Mapping[str, object]) -> Mapping[str, str]:
        self.received.append(dict(data))
        return dict(self._decrypted)


def _make_model_configurations(tenant_id: str, provider: str, secret_variable: str) -> ProviderConfigurations:
    provider_entity = ProviderEntity(
        provider=provider,
        label=I18nObject(en_US="OpenAI"),
        supported_model_types=[],
        configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
        provider_credential_schema=ProviderCredentialSchema(
            credential_form_schemas=[
                CredentialFormSchema(
                    variable=secret_variable,
                    label=I18nObject(en_US="API Key"),
                    type=FormType.SECRET_INPUT,
                )
            ]
        ),
    )
    configs = ProviderConfigurations(tenant_id=tenant_id)
    configs[provider] = ProviderConfiguration(
        tenant_id=tenant_id,
        provider=provider_entity,
        preferred_provider_type=ProviderType.CUSTOM,
        using_provider_type=ProviderType.CUSTOM,
        system_configuration=SystemConfiguration(enabled=False),
        custom_configuration=CustomConfiguration(provider=None),
        model_settings=[],
    )
    return configs


def test_runtime_credentials_payload_accepts_items() -> None:
    payload = InnerRuntimeCredentialsResolvePayload.model_validate(
        {
            "tenant_id": "tenant-1",
            "credentials": [
                {
                    "credential_id": "credential-1",
                    "provider": "langgenius/openai/openai",
                    "kind": "model",
                }
            ],
        }
    )

    assert payload.tenant_id == "tenant-1"
    assert payload.credentials[0].provider == "langgenius/openai/openai"
    assert payload.credentials[0].kind == "model"


def test_runtime_model_credentials_resolve_returns_decrypted_values(
    app: Flask,
    sqlite_session: Session,
) -> None:
    provider_configurations = _make_model_configurations(
        tenant_id="tenant-1",
        provider="langgenius/openai/openai",
        secret_variable="openai_api_key",
    )
    decrypt_calls: list[tuple[str, str]] = []

    def fake_decrypt_token(*, tenant_id: str, token: str) -> str:
        decrypt_calls.append((tenant_id, token))
        return "sk-test"

    credential = ProviderCredential(
        tenant_id="tenant-1",
        provider_name="langgenius/openai/openai",
        credential_name="OpenAI",
        encrypted_config='{"openai_api_key":"encrypted","api_base":"https://api.openai.com/v1"}',
    )
    credential.id = "credential-1"
    sqlite_session.add(credential)
    sqlite_session.commit()

    handler = EnterpriseRuntimeCredentialsResolve(
        load_model_configurations=lambda _tenant_id: provider_configurations,
        decrypt_token=fake_decrypt_token,
    )
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [
            {
                "credential_id": "credential-1",
                "provider": "langgenius/openai/openai",
                "kind": "model",
            }
        ],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(
            handler, sqlite_session, InnerRuntimeCredentialsResolvePayload.model_validate(payload)
        )

    assert status_code == 200
    assert body["credentials"][0]["kind"] == "model"
    assert body["credentials"][0]["values"]["openai_api_key"] == "sk-test"
    assert body["credentials"][0]["values"]["api_base"] == "https://api.openai.com/v1"
    assert decrypt_calls == [("tenant-1", "encrypted")]


def test_runtime_model_credentials_resolve_rejects_unknown_provider(
    app: Flask,
    unbound_session: Session,
) -> None:
    handler = EnterpriseRuntimeCredentialsResolve(
        load_model_configurations=lambda tenant_id: ProviderConfigurations(tenant_id=tenant_id),
    )
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": "credential-1", "provider": "missing", "kind": "model"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(
            handler, unbound_session, InnerRuntimeCredentialsResolvePayload.model_validate(payload)
        )

    assert status_code == 404
    assert "provider" in body["message"]


def test_runtime_tool_credentials_resolve_returns_decrypted_values(
    app: Flask,
    sqlite_session: Session,
) -> None:
    provider_controller = _StubToolProviderController(schemas=[])
    provider_encrypter = _RecordingProviderEncrypter({"tavily_api_key": "tvly-secret"})
    factory_calls: list[tuple[str, list[BasicProviderConfig]]] = []

    def fake_encrypter_factory(
        *,
        tenant_id: str,
        config: list[BasicProviderConfig],
        cache: ProviderConfigCache,
    ) -> tuple[_RecordingProviderEncrypter, ProviderConfigCache]:
        factory_calls.append((tenant_id, config))
        return provider_encrypter, cache

    builtin_provider = BuiltinToolProvider(
        tenant_id="tenant-1",
        user_id="user-1",
        provider="langgenius/tavily/tavily",
        name="Tavily",
        encrypted_credentials=json.dumps({"tavily_api_key": "encrypted"}),
    )
    builtin_provider.id = "credential-1"
    sqlite_session.add(builtin_provider)
    sqlite_session.commit()

    handler = EnterpriseRuntimeCredentialsResolve(
        load_builtin_tool_provider=lambda _provider, _tenant_id: provider_controller,
        provider_encrypter_factory=fake_encrypter_factory,
    )
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [
            {
                "credential_id": "credential-1",
                "provider": "langgenius/tavily/tavily",
                "kind": "tool",
            }
        ],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(
            handler, sqlite_session, InnerRuntimeCredentialsResolvePayload.model_validate(payload)
        )

    assert status_code == 200
    assert body["credentials"][0]["kind"] == "tool"
    assert body["credentials"][0]["provider"] == "langgenius/tavily/tavily"
    assert body["credentials"][0]["values"]["tavily_api_key"] == "tvly-secret"
    assert factory_calls == [("tenant-1", [])]
    assert provider_encrypter.received == [{"tavily_api_key": "encrypted"}]


def test_runtime_tool_credentials_resolve_rejects_unknown_credential(
    app: Flask,
    sqlite_session: Session,
) -> None:
    # The requested id exists for another tenant, proving the resolver does not
    # expose a credential across workspace boundaries.
    builtin_provider = BuiltinToolProvider(
        tenant_id="tenant-2",
        user_id="user-2",
        provider="langgenius/tavily/tavily",
        name="Other workspace Tavily",
        encrypted_credentials=json.dumps({"tavily_api_key": "encrypted"}),
    )
    builtin_provider.id = "missing"
    sqlite_session.add(builtin_provider)
    sqlite_session.commit()

    handler = EnterpriseRuntimeCredentialsResolve(
        load_builtin_tool_provider=lambda _provider, _tenant_id: _StubToolProviderController(schemas=[]),
    )
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": "missing", "provider": "langgenius/tavily/tavily", "kind": "tool"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(
            handler, sqlite_session, InnerRuntimeCredentialsResolvePayload.model_validate(payload)
        )

    assert status_code == 404
    assert "credential" in body["message"]


def test_runtime_credentials_resolve_rejects_unknown_kind(app: Flask, unbound_session: Session) -> None:
    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": "credential-1", "provider": "x", "kind": "secret"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(
            handler, unbound_session, InnerRuntimeCredentialsResolvePayload.model_validate(payload)
        )

    assert status_code == 400
    assert "kind" in body["message"]


def test_invalid_body_is_rejected_before_the_handler_runs(app: Flask) -> None:
    """The tests above unwrap the view, so this is what covers the decorator."""
    handler = EnterpriseRuntimeCredentialsResolve()

    with (
        patch("controllers.console.wraps._is_setup_completed", return_value=True),
        config_overrides_context(INNER_API=True, INNER_API_KEY="inner-api-key"),
        app.test_request_context(
            method="POST",
            json={},
            headers={"X-Inner-Api-Key": "inner-api-key"},
        ),
        pytest.raises(UnprocessableEntity),
    ):
        handler.post()

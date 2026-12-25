"""Unit tests for runtime credential inner API."""

import inspect
import json
from collections.abc import Mapping
from typing import override

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import UnprocessableEntity

from controllers.console.wraps import _is_setup_completed
from controllers.inner_api.runtime_credentials import (
    EnterpriseRuntimeCredentialsResolve,
    InnerRuntimeCredentialResolveItem,
    InnerRuntimeCredentialsResolvePayload,
)
from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations
from core.entities.provider_entities import (
    BasicProviderConfig,
    CustomConfiguration,
    ProviderConfig,
    ProviderConfigType,
    SystemConfiguration,
)
from core.helper.provider_cache import NoOpProviderCredentialCache
from core.helper.provider_encryption import ProviderConfigCache, ProviderConfigEncrypter
from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.entities.common_entities import I18nObject as ToolI18nObject
from core.tools.entities.tool_entities import ToolProviderEntity, ToolProviderIdentity
from extensions.ext_application_services import ApplicationServices
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    CredentialFormSchema,
    FormType,
    ProviderCredentialSchema,
    ProviderEntity,
)
from models.model import DifySetup
from models.provider import ProviderCredential, ProviderType
from models.tools import BuiltinToolProvider
from tests.helpers.unit.config_override import config_overrides_context


class _ConcreteBuiltinToolProviderController(BuiltinToolProviderController):
    @override
    def _validate_credentials(self, user_id: str, credentials: Mapping[str, object]) -> None:
        return None


def _make_builtin_tool_provider_controller(
    name: str,
    *,
    credentials_schema: list[ProviderConfig] | None = None,
) -> _ConcreteBuiltinToolProviderController:
    return _ConcreteBuiltinToolProviderController(
        entity=ToolProviderEntity(
            identity=ToolProviderIdentity(
                author="Dify",
                name=name,
                label=ToolI18nObject(en_US=name),
                description=ToolI18nObject(en_US=f"{name} description"),
                icon="icon.svg",
            ),
            credentials_schema=credentials_schema or [],
        )
    )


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
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id="credential-1",
                provider="langgenius/openai/openai",
                kind="model",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, sqlite_session, payload)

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
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id="credential-1",
                provider="missing",
                kind="model",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, unbound_session, payload)

    assert status_code == 404
    assert "provider" in body["message"]


def test_runtime_tool_credentials_resolve_returns_decrypted_values(
    app: Flask,
    sqlite_session: Session,
) -> None:
    provider_controller = _make_builtin_tool_provider_controller(
        "langgenius/tavily/tavily",
        credentials_schema=[
            ProviderConfig(
                name="tavily_api_key",
                type=ProviderConfigType.TEXT_INPUT,
                label=ToolI18nObject(en_US="API Key"),
                required=True,
            )
        ],
    )
    factory_calls: list[tuple[str, list[BasicProviderConfig]]] = []

    def real_noop_cache_encrypter_factory(
        *,
        tenant_id: str,
        config: list[BasicProviderConfig],
        cache: ProviderConfigCache,
    ) -> tuple[ProviderConfigEncrypter, ProviderConfigCache]:
        del cache
        factory_calls.append((tenant_id, config))
        noop_cache = NoOpProviderCredentialCache()
        return (
            ProviderConfigEncrypter(
                tenant_id=tenant_id,
                config=config,
                provider_config_cache=noop_cache,
            ),
            noop_cache,
        )

    builtin_provider = BuiltinToolProvider(
        tenant_id="tenant-1",
        user_id="user-1",
        provider="langgenius/tavily/tavily",
        name="Tavily",
        encrypted_credentials=json.dumps({"tavily_api_key": "tvly-secret"}),
    )
    builtin_provider.id = "credential-1"
    sqlite_session.add(builtin_provider)
    sqlite_session.commit()

    handler = EnterpriseRuntimeCredentialsResolve(
        load_builtin_tool_provider=lambda _provider, _tenant_id: provider_controller,
        provider_encrypter_factory=real_noop_cache_encrypter_factory,
    )
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id="credential-1",
                provider="langgenius/tavily/tavily",
                kind="tool",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, sqlite_session, payload)

    assert status_code == 200
    assert body["credentials"][0]["kind"] == "tool"
    assert body["credentials"][0]["provider"] == "langgenius/tavily/tavily"
    assert body["credentials"][0]["values"]["tavily_api_key"] == "tvly-secret"
    assert factory_calls == [
        ("tenant-1", [BasicProviderConfig(name="tavily_api_key", type=ProviderConfigType.TEXT_INPUT)])
    ]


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
        load_builtin_tool_provider=lambda _provider, _tenant_id: _make_builtin_tool_provider_controller(
            "langgenius/tavily/tavily"
        ),
    )
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id="missing",
                provider="langgenius/tavily/tavily",
                kind="tool",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, sqlite_session, payload)

    assert status_code == 404
    assert "credential" in body["message"]


def test_runtime_credentials_resolve_rejects_unknown_kind(app: Flask, unbound_session: Session) -> None:
    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id="credential-1",
                provider="x",
                kind="secret",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, unbound_session, payload)

    assert status_code == 400
    assert "kind" in body["message"]


@pytest.mark.parametrize("sqlite_session", [(DifySetup,)], indirect=True)
def test_invalid_body_is_rejected_before_the_handler_runs(
    app: Flask, sqlite_session: Session, application_service_graph: ApplicationServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With setup complete, reject an empty request before resolution and leave the setup cache clear."""
    monkeypatch.setitem(app.extensions, "application_services", application_service_graph)
    sqlite_session.add(DifySetup(version="1.0.0"))
    sqlite_session.commit()
    handler = EnterpriseRuntimeCredentialsResolve()

    _is_setup_completed.reset_success()
    try:
        with (
            config_overrides_context(INNER_API=True, INNER_API_KEY="inner-api-key"),
            app.test_request_context(
                method="POST",
                json={},
                headers={"X-Inner-Api-Key": "inner-api-key"},
            ),
            pytest.raises(UnprocessableEntity),
        ):
            handler.post()
    finally:
        _is_setup_completed.reset_success()

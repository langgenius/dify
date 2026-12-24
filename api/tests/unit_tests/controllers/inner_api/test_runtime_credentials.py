"""Unit tests for runtime credential inner API."""

import inspect
import json
from collections.abc import Generator, Mapping
from contextlib import AbstractContextManager, contextmanager
from typing import override

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import UnprocessableEntity

from controllers.inner_api import runtime_credentials as runtime_credentials_module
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
from core.tools.entities.tool_entities import ApiProviderSchemaType, ToolProviderEntity, ToolProviderIdentity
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
from models.tools import ApiToolProvider, BuiltinToolProvider
from services.credentials.mcp_runtime import MCPCredentialUnavailableError
from services.credentials.refresh import CredentialRefreshUnavailableError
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
        body, status_code = unwrapped(handler, payload)

    assert status_code == 200
    assert body["credentials"][0]["kind"] == "model"
    assert body["credentials"][0]["values"]["openai_api_key"] == "sk-test"
    assert body["credentials"][0]["values"]["api_base"] == "https://api.openai.com/v1"
    assert decrypt_calls == [("tenant-1", "encrypted")]


@pytest.mark.usefixtures("unbound_session")
def test_runtime_model_credentials_resolve_rejects_unknown_provider(
    app: Flask,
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
        body, status_code = unwrapped(handler, payload)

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
        body, status_code = unwrapped(handler, payload)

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
        body, status_code = unwrapped(handler, payload)

    assert status_code == 404
    assert "credential" in body["message"]


@pytest.mark.usefixtures("unbound_session")
def test_runtime_credentials_resolve_rejects_unknown_kind(app: Flask) -> None:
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
        body, status_code = unwrapped(handler, payload)

    assert status_code == 400
    assert "kind" in body["message"]


@pytest.mark.parametrize("sqlite_session", [(DifySetup,)], indirect=True)
def test_invalid_body_is_rejected_before_the_handler_runs(app: Flask, sqlite_session: Session) -> None:
    """The tests above unwrap the view, so this is what covers the decorator."""
    sqlite_session.add(DifySetup(version="1.0.0"))
    sqlite_session.commit()
    handler = EnterpriseRuntimeCredentialsResolve()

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


@pytest.mark.parametrize(("failure", "status"), [(None, 200), ("permanent", 404), ("temporary", 503)])
@pytest.mark.parametrize("identity_mode", ["off", "idp_token"])
def test_mcp_inner_api_boundary(
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    failure: str | None,
    status: int,
    identity_mode: str,
) -> None:
    sqlite_session.add(DifySetup(version="1.0.0"))
    sqlite_session.commit()
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [
            {
                "credential_id": "mcp-id",
                "provider": "mcp-server",
                "kind": "mcp",
                "failed_credential_digest": "a" * 64,
            }
        ],
    }
    calls: list[dict[str, object]] = []

    class _FakeMCPService:
        def resolve(self, **kwargs: object) -> dict[str, object]:
            calls.append(kwargs)
            if failure == "permanent":
                raise MCPCredentialUnavailableError("sensitive upstream details")
            if failure == "temporary":
                raise CredentialRefreshUnavailableError()
            return {
                "server_url": "https://mcp.example",
                "headers": {"Authorization": "Bearer new", "X-User": "{{request.headers.X-User}}"},
                "identity_mode": identity_mode,
                "provider_oauth": identity_mode == "off",
            }

    monkeypatch.setattr(runtime_credentials_module, "mcp_credential_service", lambda: _FakeMCPService())
    handler = EnterpriseRuntimeCredentialsResolve()
    with (
        config_overrides_context(INNER_API=True, INNER_API_KEY="inner-api-key"),
        app.test_request_context(
            method="POST",
            json=payload,
            headers={"X-Inner-Api-Key": "inner-api-key"},
        ),
    ):
        body, actual_status = handler.post()

    assert actual_status == status
    assert "sensitive" not in json.dumps(body)
    assert calls == [
        {
            "workspace_id": "tenant-1",
            "provider": "mcp-server",
            "credential_id": "mcp-id",
            "failed_credential_digest": "a" * 64,
        }
    ]
    if status == 200:
        values = {
            "server_url": "https://mcp.example",
            "headers": {"Authorization": "Bearer new", "X-User": "{{request.headers.X-User}}"},
        }
        assert body["credentials"][0] == {
            "credential_id": "mcp-id",
            "provider": "mcp-server",
            "kind": "mcp",
            "values": values
            | (
                {"credential_version": "2851617be6f6163466da3896d4c782192f0c3d56ce2f06c88e26c445b7c68c4b"}
                if identity_mode == "off"
                else {}
            ),
            "identity_mode": identity_mode,
        }
    elif status == 404:
        assert body["cause"] == "reauthorization_required"


def test_mcp_resolution_does_not_inherit_an_open_database_session(
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = "langgenius/openai/openai"
    credential = ProviderCredential(
        tenant_id="tenant-1",
        provider_name=provider,
        credential_name="OpenAI",
        encrypted_config='{"openai_api_key":"encrypted"}',
    )
    credential.id = "credential-1"
    sqlite_session.add(credential)
    sqlite_session.commit()
    model_configurations = _make_model_configurations(
        tenant_id="tenant-1",
        provider=provider,
        secret_variable="openai_api_key",
    )
    original_create_session = runtime_credentials_module.session_factory.create_session
    open_sessions = 0

    class _TrackedFactory:
        def create_session(self) -> AbstractContextManager[Session]:
            @contextmanager
            def _session() -> Generator[Session]:
                nonlocal open_sessions
                with original_create_session() as session:
                    open_sessions += 1
                    try:
                        yield session
                    finally:
                        open_sessions -= 1

            return _session()

    observed_open_sessions: list[int] = []

    class _FakeMCPService:
        def resolve(self, **_kwargs: object) -> dict[str, object]:
            observed_open_sessions.append(open_sessions)
            return {
                "server_url": "https://mcp.example",
                "headers": {},
                "identity_mode": "off",
                "provider_oauth": False,
            }

    def fake_decrypt_token(*, tenant_id: str, token: str) -> str:
        del tenant_id, token
        return "sk-test"

    monkeypatch.setattr(runtime_credentials_module, "session_factory", _TrackedFactory())
    monkeypatch.setattr(runtime_credentials_module, "mcp_credential_service", lambda: _FakeMCPService())
    handler = EnterpriseRuntimeCredentialsResolve(
        load_model_configurations=lambda _tenant_id: model_configurations,
        decrypt_token=fake_decrypt_token,
    )
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(credential_id="credential-1", provider=provider, kind="model"),
            InnerRuntimeCredentialResolveItem(
                credential_id="mcp-id",
                provider="mcp-server",
                kind="mcp",
                failed_credential_digest="a" * 64,
            ),
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, payload)

    assert status_code == 200
    assert observed_open_sessions == [0]
    assert open_sessions == 0


def test_mcp_invalid_digest_is_rejected_before_resolution(
    app: Flask,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sqlite_session.add(DifySetup(version="1.0.0"))
    sqlite_session.commit()

    def _unexpected_factory() -> None:
        raise AssertionError("MCP credential resolution must not run for invalid digests")

    monkeypatch.setattr(runtime_credentials_module, "mcp_credential_service", _unexpected_factory)
    handler = EnterpriseRuntimeCredentialsResolve()
    with (
        config_overrides_context(INNER_API=True, INNER_API_KEY="inner-api-key"),
        app.test_request_context(
            method="POST",
            json={
                "tenant_id": "tenant-1",
                "credentials": [
                    {"credential_id": "id", "provider": "server", "kind": "mcp", "failed_credential_digest": "bad"}
                ],
            },
            headers={"X-Inner-Api-Key": "inner-api-key"},
        ),
        pytest.raises(UnprocessableEntity),
    ):
        handler.post()


def _make_api_provider(
    *,
    provider_id: str,
    tenant_id: str = "tenant-1",
    credentials_str: str,
    tools_str: str = '[{"server_url":"https://api.example.com/v1/weather","method":"get","operation_id":"getWeather","author":"","openapi":{}}]',
) -> ApiToolProvider:
    provider = ApiToolProvider(
        name="Weather API",
        icon='{"background":"#fff","content":"W"}',
        schema="{}",
        schema_type_str=ApiProviderSchemaType.OPENAPI,
        user_id="user-1",
        tenant_id=tenant_id,
        description="Weather",
        tools_str=tools_str,
        credentials_str=credentials_str,
    )
    provider.id = provider_id
    return provider


def test_runtime_api_credentials_resolve_none_strips_legacy_keys(app: Flask, sqlite_session: Session) -> None:
    provider_id = "11111111-1111-4111-8111-111111111111"
    tools_str = '[{"server_url":"https://api.example.com/v1/weather","method":"get","operation_id":"getWeather","author":"","openapi":{}}]'
    sqlite_session.add(
        _make_api_provider(
            provider_id=provider_id,
            credentials_str=json.dumps(
                {
                    "auth_type": "none",
                    "api_key_header": "Authorization",
                    "api_key_value": "stale-encrypted",
                    "extra_field": "drop-me",
                }
            ),
            tools_str=tools_str,
        )
    )
    sqlite_session.commit()
    decrypt_calls: list[tuple[str, str]] = []

    def fake_decrypt_token(*, tenant_id: str, token: str) -> str:
        decrypt_calls.append((tenant_id, token))
        return "should-not-be-used"

    handler = EnterpriseRuntimeCredentialsResolve(decrypt_token=fake_decrypt_token)
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id=provider_id,
                provider=provider_id,
                kind="api",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, payload)

    assert status_code == 200
    assert body["credentials"][0] == {
        "credential_id": provider_id,
        "provider": provider_id,
        "kind": "api",
        "values": {"auth_type": "none"},
        "api_tools_str": tools_str,
    }
    assert decrypt_calls == []


@pytest.mark.parametrize("auth_type", ["api_key_header", "api_key"])
@pytest.mark.parametrize("prefix", ["bearer", None])
def test_runtime_api_credentials_resolve_header_decrypts_strictly(
    app: Flask,
    sqlite_session: Session,
    auth_type: str,
    prefix: str | None,
) -> None:
    """A stored header credential decrypts once and returns only configured options."""
    provider_id = "22222222-2222-4222-8222-222222222222"
    sqlite_session.add(
        _make_api_provider(
            provider_id=provider_id,
            credentials_str=json.dumps(
                {
                    "auth_type": auth_type,
                    "api_key_header": "X-API-Key",
                    "api_key_header_prefix": prefix,
                    "api_key_value": "enc-token",
                    "api_key_query_param": "ignored",
                }
            ),
        )
    )
    sqlite_session.commit()
    decrypt_calls: list[tuple[str, str]] = []

    def fake_decrypt_token(*, tenant_id: str, token: str) -> str:
        decrypt_calls.append((tenant_id, token))
        return "plain-secret"

    handler = EnterpriseRuntimeCredentialsResolve(decrypt_token=fake_decrypt_token)
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id=provider_id,
                provider=provider_id,
                kind="api",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, payload)

    assert status_code == 200
    assert body["credentials"][0]["values"] == {
        "auth_type": auth_type,
        "api_key_header": "X-API-Key",
        **({"api_key_header_prefix": prefix} if prefix is not None else {}),
        "api_key_value": "plain-secret",
    }
    assert decrypt_calls == [("tenant-1", "enc-token")]


def test_runtime_api_credentials_resolve_query_auth(app: Flask, sqlite_session: Session) -> None:
    provider_id = "33333333-3333-4333-8333-333333333333"
    sqlite_session.add(
        _make_api_provider(
            provider_id=provider_id,
            credentials_str=json.dumps(
                {
                    "auth_type": "api_key_query",
                    "api_key_query_param": "token",
                    "api_key_value": "enc-query-key",
                    "api_key_header": "ignored",
                }
            ),
        )
    )
    sqlite_session.commit()
    decrypt_calls: list[tuple[str, str]] = []

    def fake_decrypt_token(*, tenant_id: str, token: str) -> str:
        decrypt_calls.append((tenant_id, token))
        return "query-secret"

    handler = EnterpriseRuntimeCredentialsResolve(decrypt_token=fake_decrypt_token)
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id=provider_id,
                provider=provider_id,
                kind="api",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, payload)

    assert status_code == 200
    assert body["credentials"][0]["values"] == {
        "auth_type": "api_key_query",
        "api_key_query_param": "token",
        "api_key_value": "query-secret",
    }
    assert decrypt_calls == [("tenant-1", "enc-query-key")]


def test_runtime_api_credentials_resolve_fails_on_decrypt_error(app: Flask, sqlite_session: Session) -> None:
    provider_id = "44444444-4444-4444-8444-444444444444"
    sqlite_session.add(
        _make_api_provider(
            provider_id=provider_id,
            credentials_str=json.dumps({"auth_type": "api_key_header", "api_key_value": "corrupt"}),
        )
    )
    sqlite_session.commit()

    def fake_decrypt_token(*, tenant_id: str, token: str) -> str:
        del tenant_id, token
        raise ValueError("bad ciphertext")

    handler = EnterpriseRuntimeCredentialsResolve(decrypt_token=fake_decrypt_token)
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id=provider_id,
                provider=provider_id,
                kind="api",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, payload)

    assert status_code == 400
    assert body["cause"] == "api_credential_invalid"
    assert "bad ciphertext" not in body["message"]


def test_runtime_api_credentials_resolve_rejects_cross_tenant_and_mismatch(
    app: Flask,
    sqlite_session: Session,
) -> None:
    provider_id = "55555555-5555-4555-8555-555555555555"
    sqlite_session.add(
        _make_api_provider(
            provider_id=provider_id,
            tenant_id="tenant-2",
            credentials_str=json.dumps({"auth_type": "none"}),
        )
    )
    sqlite_session.commit()
    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)

    # Cross-tenant lookup returns 404.
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id=provider_id,
                provider=provider_id,
                kind="api",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, payload)
    assert status_code == 404
    assert body["cause"] == "api_provider_not_found"

    # Mismatched credential_id != provider returns 400.
    mismatch_payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-2",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id=provider_id,
                provider="other-id",
                kind="api",
            )
        ],
    )
    with app.test_request_context(json=mismatch_payload.model_dump()):
        body, status_code = unwrapped(handler, mismatch_payload)
    assert status_code == 400
    assert body["cause"] == "api_credential_invalid"


@pytest.mark.parametrize(
    ("credentials_str", "tools_str"),
    [
        ("not-json", '[{"operation_id":"a"}]'),
        (json.dumps({"auth_type": "oauth"}), '[{"operation_id":"a"}]'),
        (json.dumps({"auth_type": "api_key_header", "api_key_value": 123}), '[{"operation_id":"a"}]'),
        (json.dumps({"auth_type": "none"}), "   "),
    ],
)
def test_runtime_api_credentials_resolve_rejects_invalid_stored_config(
    app: Flask,
    sqlite_session: Session,
    credentials_str: str,
    tools_str: str,
) -> None:
    provider_id = "66666666-6666-4666-8666-666666666666"
    sqlite_session.add(
        _make_api_provider(
            provider_id=provider_id,
            credentials_str=credentials_str,
            tools_str=tools_str,
        )
    )
    sqlite_session.commit()
    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = InnerRuntimeCredentialsResolvePayload(
        tenant_id="tenant-1",
        credentials=[
            InnerRuntimeCredentialResolveItem(
                credential_id=provider_id,
                provider=provider_id,
                kind="api",
            )
        ],
    )
    with app.test_request_context(json=payload.model_dump()):
        body, status_code = unwrapped(handler, payload)

    assert status_code == 400
    assert body["cause"] == "api_credential_invalid"

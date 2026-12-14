"""Unit tests for runtime credential inner API."""

import inspect
import json
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from werkzeug.exceptions import UnprocessableEntity

from controllers.inner_api.runtime_credentials import (
    EnterpriseRuntimeCredentialsResolve,
    InnerRuntimeCredentialsResolvePayload,
)
from core.entities.provider_entities import ProviderConfig
from core.tools.entities.tool_entities import ApiProviderSchemaType
from graphon.model_runtime.entities.provider_entities import CredentialFormSchema
from models.provider import ProviderCredential
from models.tools import ApiToolProvider, BuiltinToolProvider
from tests.helpers.unit.config_override import config_overrides_context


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


@patch("controllers.inner_api.runtime_credentials.encrypter.decrypt_token")
@patch("controllers.inner_api.runtime_credentials.db")
@patch("controllers.inner_api.runtime_credentials.create_plugin_provider_manager")
@pytest.mark.parametrize("sqlite_session", [(ProviderCredential,)], indirect=True)
def test_runtime_model_credentials_resolve_returns_decrypted_values(
    mock_provider_manager_factory: MagicMock,
    mock_db: MagicMock,
    mock_decrypt_token: MagicMock,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
    credential_form_schemas: list[CredentialFormSchema] = []
    provider_configuration = MagicMock()
    provider_configuration.provider.provider_credential_schema.credential_form_schemas = credential_form_schemas
    provider_configuration.extract_secret_variables.return_value = ["openai_api_key"]
    provider_configuration._get_provider_names.return_value = ["langgenius/openai/openai", "openai"]

    provider_configurations = MagicMock()
    provider_configurations.get.return_value = provider_configuration
    provider_manager = MagicMock()
    provider_manager.get_configurations.return_value = provider_configurations
    mock_provider_manager_factory.return_value = provider_manager

    credential = ProviderCredential(
        tenant_id="tenant-1",
        provider_name="langgenius/openai/openai",
        credential_name="OpenAI",
        encrypted_config='{"openai_api_key":"encrypted","api_base":"https://api.openai.com/v1"}',
    )
    credential.id = "credential-1"
    sqlite_session.add(credential)
    sqlite_session.commit()
    mock_db.engine = sqlite_engine
    mock_decrypt_token.return_value = "sk-test"

    handler = EnterpriseRuntimeCredentialsResolve()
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
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 200
    assert body["credentials"][0]["kind"] == "model"
    assert body["credentials"][0]["values"]["openai_api_key"] == "sk-test"
    assert body["credentials"][0]["values"]["api_base"] == "https://api.openai.com/v1"
    mock_decrypt_token.assert_called_once_with(tenant_id="tenant-1", token="encrypted")


@patch("controllers.inner_api.runtime_credentials.create_plugin_provider_manager")
def test_runtime_model_credentials_resolve_rejects_unknown_provider(
    mock_provider_manager_factory: MagicMock, app: Flask
) -> None:
    provider_configurations = MagicMock()
    provider_configurations.get.return_value = None
    provider_manager = MagicMock()
    provider_manager.get_configurations.return_value = provider_configurations
    mock_provider_manager_factory.return_value = provider_manager

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": "credential-1", "provider": "missing", "kind": "model"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 404
    assert "provider" in body["message"]


@patch("controllers.inner_api.runtime_credentials.create_provider_encrypter")
@patch("controllers.inner_api.runtime_credentials.db")
@patch("controllers.inner_api.runtime_credentials.ToolManager")
@pytest.mark.parametrize("sqlite_session", [(BuiltinToolProvider,)], indirect=True)
def test_runtime_tool_credentials_resolve_returns_decrypted_values(
    mock_tool_manager: MagicMock,
    mock_db: MagicMock,
    mock_create_encrypter: MagicMock,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
    credentials_schema: list[ProviderConfig] = []
    provider_controller = MagicMock()
    provider_controller.get_credentials_schema_by_type.return_value = credentials_schema
    mock_tool_manager.get_builtin_provider.return_value = provider_controller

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
    mock_db.engine = sqlite_engine

    provider_encrypter = MagicMock()
    provider_encrypter.decrypt.return_value = {"tavily_api_key": "tvly-secret"}
    mock_create_encrypter.return_value = (provider_encrypter, MagicMock())

    handler = EnterpriseRuntimeCredentialsResolve()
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
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 200
    assert body["credentials"][0]["kind"] == "tool"
    assert body["credentials"][0]["provider"] == "langgenius/tavily/tavily"
    assert body["credentials"][0]["values"]["tavily_api_key"] == "tvly-secret"
    provider_encrypter.decrypt.assert_called_once_with({"tavily_api_key": "encrypted"})


@patch("controllers.inner_api.runtime_credentials.db")
@patch("controllers.inner_api.runtime_credentials.ToolManager")
@pytest.mark.parametrize("sqlite_session", [(BuiltinToolProvider,)], indirect=True)
def test_runtime_tool_credentials_resolve_rejects_unknown_credential(
    mock_tool_manager: MagicMock,
    mock_db: MagicMock,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
    mock_tool_manager.get_builtin_provider.return_value = MagicMock()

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
    mock_db.engine = sqlite_engine

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": "missing", "provider": "langgenius/tavily/tavily", "kind": "tool"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 404
    assert "credential" in body["message"]


def test_runtime_credentials_resolve_rejects_unknown_kind(app: Flask) -> None:
    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": "credential-1", "provider": "x", "kind": "secret"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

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


@pytest.mark.parametrize(("failure", "status"), [(None, 200), ("permanent", 404), ("temporary", 503)])
@pytest.mark.parametrize("identity_mode", ["off", "idp_token"])
def test_mcp_inner_api_boundary(app: Flask, failure: str | None, status: int, identity_mode: str) -> None:
    from services.credentials.mcp_runtime import MCPCredentialUnavailableError
    from services.credentials.refresh import CredentialRefreshUnavailableError

    payload = {
        "tenant_id": "tenant-1",
        "credentials": [
            {"credential_id": "mcp-id", "provider": "mcp-server", "kind": "mcp", "failed_credential_digest": "a" * 64}
        ],
    }
    handler = EnterpriseRuntimeCredentialsResolve()
    with (
        patch("controllers.console.wraps._is_setup_completed", return_value=True),
        config_overrides_context(INNER_API=True, INNER_API_KEY="inner-api-key"),
        patch("controllers.inner_api.runtime_credentials.mcp_credential_service") as factory,
        app.test_request_context(method="POST", json=payload, headers={"X-Inner-Api-Key": "inner-api-key"}),
    ):
        service = factory.return_value
        values = {
            "server_url": "https://mcp.example",
            "headers": {"Authorization": "Bearer new", "X-User": "{{request.headers.X-User}}"},
        }
        service.resolve.return_value = {
            **values,
            "identity_mode": identity_mode,
            "provider_oauth": identity_mode == "off",
        }
        if failure == "permanent":
            service.resolve.side_effect = MCPCredentialUnavailableError("sensitive upstream details")
        elif failure == "temporary":
            service.resolve.side_effect = CredentialRefreshUnavailableError()
        body, actual_status = handler.post()
        service.resolve.assert_called_once_with(
            workspace_id="tenant-1", provider="mcp-server", credential_id="mcp-id", failed_credential_digest="a" * 64
        )
    assert actual_status == status
    assert "sensitive" not in json.dumps(body)
    if status == 200:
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


def test_mcp_invalid_digest_is_rejected_before_resolution(app: Flask) -> None:
    with (
        patch("controllers.console.wraps._is_setup_completed", return_value=True),
        config_overrides_context(INNER_API=True, INNER_API_KEY="inner-api-key"),
        patch("controllers.inner_api.runtime_credentials.mcp_credential_service") as factory,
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
        EnterpriseRuntimeCredentialsResolve().post()
    factory.assert_not_called()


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


@patch("controllers.inner_api.runtime_credentials.encrypter.decrypt_token")
@patch("controllers.inner_api.runtime_credentials.db")
@pytest.mark.parametrize("sqlite_session", [(ApiToolProvider,)], indirect=True)
def test_runtime_api_credentials_resolve_none_strips_legacy_keys(
    mock_db: MagicMock,
    mock_decrypt_token: MagicMock,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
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
    mock_db.engine = sqlite_engine

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": provider_id, "provider": provider_id, "kind": "api"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 200
    assert body["credentials"][0] == {
        "credential_id": provider_id,
        "provider": provider_id,
        "kind": "api",
        "values": {"auth_type": "none"},
        "api_tools_str": tools_str,
    }
    mock_decrypt_token.assert_not_called()


@patch("controllers.inner_api.runtime_credentials.encrypter.decrypt_token")
@patch("controllers.inner_api.runtime_credentials.db")
@pytest.mark.parametrize("auth_type", ["api_key_header", "api_key"])
@pytest.mark.parametrize("prefix", ["bearer", None])
@pytest.mark.parametrize("sqlite_session", [(ApiToolProvider,)], indirect=True)
def test_runtime_api_credentials_resolve_header_decrypts_strictly(
    mock_db: MagicMock,
    mock_decrypt_token: MagicMock,
    auth_type: str,
    prefix: str | None,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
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
    mock_db.engine = sqlite_engine
    mock_decrypt_token.return_value = "plain-secret"

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": provider_id, "provider": provider_id, "kind": "api"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 200
    assert body["credentials"][0]["values"] == {
        "auth_type": auth_type,
        "api_key_header": "X-API-Key",
        **({"api_key_header_prefix": prefix} if prefix is not None else {}),
        "api_key_value": "plain-secret",
    }
    mock_decrypt_token.assert_called_once_with(tenant_id="tenant-1", token="enc-token")


@patch("controllers.inner_api.runtime_credentials.encrypter.decrypt_token")
@patch("controllers.inner_api.runtime_credentials.db")
@pytest.mark.parametrize("sqlite_session", [(ApiToolProvider,)], indirect=True)
def test_runtime_api_credentials_resolve_query_auth(
    mock_db: MagicMock,
    mock_decrypt_token: MagicMock,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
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
    mock_db.engine = sqlite_engine
    mock_decrypt_token.return_value = "query-secret"

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": provider_id, "provider": provider_id, "kind": "api"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 200
    assert body["credentials"][0]["values"] == {
        "auth_type": "api_key_query",
        "api_key_query_param": "token",
        "api_key_value": "query-secret",
    }
    mock_decrypt_token.assert_called_once_with(tenant_id="tenant-1", token="enc-query-key")


@patch("controllers.inner_api.runtime_credentials.encrypter.decrypt_token")
@patch("controllers.inner_api.runtime_credentials.db")
@pytest.mark.parametrize("sqlite_session", [(ApiToolProvider,)], indirect=True)
def test_runtime_api_credentials_resolve_fails_on_decrypt_error(
    mock_db: MagicMock,
    mock_decrypt_token: MagicMock,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
    provider_id = "44444444-4444-4444-8444-444444444444"
    sqlite_session.add(
        _make_api_provider(
            provider_id=provider_id,
            credentials_str=json.dumps({"auth_type": "api_key_header", "api_key_value": "corrupt"}),
        )
    )
    sqlite_session.commit()
    mock_db.engine = sqlite_engine
    mock_decrypt_token.side_effect = ValueError("bad ciphertext")

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": provider_id, "provider": provider_id, "kind": "api"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 400
    assert body["cause"] == "api_credential_invalid"
    assert "bad ciphertext" not in body["message"]


@patch("controllers.inner_api.runtime_credentials.db")
@pytest.mark.parametrize("sqlite_session", [(ApiToolProvider,)], indirect=True)
def test_runtime_api_credentials_resolve_rejects_cross_tenant_and_mismatch(
    mock_db: MagicMock,
    app: Flask,
    sqlite_engine: Engine,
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
    mock_db.engine = sqlite_engine

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)

    # Cross-tenant lookup returns 404.
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": provider_id, "provider": provider_id, "kind": "api"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))
    assert status_code == 404
    assert body["cause"] == "api_provider_not_found"

    # Mismatched credential_id != provider returns 400.
    mismatch_payload = {
        "tenant_id": "tenant-2",
        "credentials": [{"credential_id": provider_id, "provider": "other-id", "kind": "api"}],
    }
    with app.test_request_context(json=mismatch_payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(mismatch_payload))
    assert status_code == 400
    assert body["cause"] == "api_credential_invalid"


@patch("controllers.inner_api.runtime_credentials.db")
@pytest.mark.parametrize(
    ("credentials_str", "tools_str"),
    [
        ("not-json", '[{"operation_id":"a"}]'),
        (json.dumps({"auth_type": "oauth"}), '[{"operation_id":"a"}]'),
        (json.dumps({"auth_type": "api_key_header", "api_key_value": 123}), '[{"operation_id":"a"}]'),
        (json.dumps({"auth_type": "none"}), "   "),
    ],
)
@pytest.mark.parametrize("sqlite_session", [(ApiToolProvider,)], indirect=True)
def test_runtime_api_credentials_resolve_rejects_invalid_stored_config(
    mock_db: MagicMock,
    credentials_str: str,
    tools_str: str,
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session: Session,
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
    mock_db.engine = sqlite_engine

    handler = EnterpriseRuntimeCredentialsResolve()
    unwrapped = inspect.unwrap(handler.post)
    payload = {
        "tenant_id": "tenant-1",
        "credentials": [{"credential_id": provider_id, "provider": provider_id, "kind": "api"}],
    }
    with app.test_request_context(json=payload):
        body, status_code = unwrapped(handler, InnerRuntimeCredentialsResolvePayload.model_validate(payload))

    assert status_code == 400
    assert body["cause"] == "api_credential_invalid"

"""Exercise Enterprise admission, real credential queries, schema adapters and response translation."""

import pytest
from flask.testing import FlaskClient
from sqlalchemy.orm import Session

from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations
from core.entities.provider_entities import CustomConfiguration, SystemConfiguration
from core.provider_manager import ProviderManager
from core.tools.entities.tool_entities import ToolProviderEntityWithPlugin
from core.tools.plugin_tool.provider import PluginToolProviderController
from core.tools.tool_manager import ToolManager
from extensions.ext_key_provider import key_provider_manager
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    CredentialFormSchema,
    FormType,
    ProviderCredentialSchema,
    ProviderEntity,
)
from models.provider import ProviderCredential, ProviderType
from models.tools import BuiltinToolProvider

URL = "/inner/api/enterprise/credentials/resolve"
HEADERS = {"X-Inner-Api-Key": "enterprise-key"}
MODEL = {"kind": "model", "provider": "langgenius/openai/openai", "credential_id": "model-id"}
TOOL = {"kind": "tool", "provider": "org/plugin/search", "credential_id": "tool-id"}


class TenantKeys:
    def decrypt(self, tenant_id: str, ciphertext: bytes) -> str:
        assert tenant_id == "workspace"
        assert ciphertext == b"token"
        return "decrypted"


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Supply real model and tool declarations without plugin daemon or key storage I/O."""
    loads: list[str] = []
    label = I18nObject(en_US="API Key")
    form = CredentialFormSchema(variable="key", label=label, type=FormType.SECRET_INPUT)

    def catalog(_manager: ProviderManager, tenant_id: str) -> ProviderConfigurations:
        loads.append(tenant_id)
        configs = ProviderConfigurations(tenant_id=tenant_id)
        configs[MODEL["provider"]] = ProviderConfiguration(
            tenant_id=tenant_id,
            provider=ProviderEntity(
                provider=MODEL["provider"],
                label=label,
                supported_model_types=[ModelType.LLM],
                configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
                provider_credential_schema=ProviderCredentialSchema(credential_form_schemas=[form]),
            ),
            preferred_provider_type=ProviderType.CUSTOM,
            using_provider_type=ProviderType.CUSTOM,
            system_configuration=SystemConfiguration(enabled=False),
            custom_configuration=CustomConfiguration(provider=None, models=[]),
            model_settings=[],
        )
        return configs

    tool = PluginToolProviderController(
        entity=ToolProviderEntityWithPlugin.model_validate(
            {
                "identity": {
                    "author": "org",
                    "name": "search",
                    "description": {"en_US": "Search"},
                    "icon": "icon.svg",
                    "label": {"en_US": "Search"},
                },
                "credentials_schema": [{"name": "key", "type": "secret-input", "label": {"en_US": "API key"}}],
            }
        ),
        plugin_id="org/plugin",
        plugin_unique_identifier="org/plugin:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        tenant_id="workspace",
    )
    monkeypatch.setattr(ProviderManager, "get_configurations", catalog)
    monkeypatch.setattr(ToolManager, "_hardcoded_providers", {TOOL["provider"]: tool})
    monkeypatch.setattr(key_provider_manager, "_provider", TenantKeys())
    return loads


@pytest.mark.parametrize("items", [[], [TOOL], [TOOL, MODEL, TOOL, MODEL]])
def test_resolves_in_order_with_one_lazy_catalog(
    credential_client: FlaskClient, providers: list[str], sqlite_session: Session, items: list[dict[str, str]]
) -> None:
    config = '{"key":"dG9rZW4=", "url":"unchanged"}'
    model = ProviderCredential(
        tenant_id="workspace", provider_name="openai", credential_name="OpenAI", encrypted_config=config
    )
    model.id = MODEL["credential_id"]
    tool = BuiltinToolProvider(
        tenant_id="workspace", user_id="owner", provider=TOOL["provider"], name="Search", encrypted_credentials=config
    )
    tool.id = TOOL["credential_id"]
    sqlite_session.add_all([model, tool])
    sqlite_session.commit()

    response = credential_client.post(URL, headers=HEADERS, json={"tenant_id": "workspace", "credentials": items})

    assert response.status_code == 200
    assert response.get_json() == {
        "credentials": [{**item, "values": {"key": "decrypted", "url": "unchanged"}} for item in items]
    }
    assert providers == (["workspace"] if MODEL in items else [])


@pytest.mark.parametrize(
    ("item", "status", "message"),
    [
        ({**MODEL, "kind": "secret"}, 400, "unsupported credential kind 'secret'"),
        ({**MODEL, "provider": "missing"}, 404, "provider 'missing' not found"),
        ({**MODEL, "provider": "bad name"}, 404, "provider 'bad name' not found"),
        ({**MODEL, "provider": ""}, 404, "provider '' not found"),
        (MODEL, 404, "credential 'model-id' not found"),
        (TOOL, 404, "credential 'tool-id' not found"),
    ],
)
def test_first_failure_preserves_status_and_message(
    credential_client: FlaskClient, providers: list[str], item: dict[str, str], status: int, message: str
) -> None:
    response = credential_client.post(
        URL, headers=HEADERS, json={"tenant_id": "workspace", "credentials": [item, MODEL]}
    )
    assert response.status_code == status
    assert response.get_json() == {"message": message}
    assert providers == (["workspace"] if item["kind"] == "model" else [])


def test_enterprise_key_precedes_payload_validation(credential_client: FlaskClient) -> None:
    assert credential_client.post(URL, headers={"X-Inner-Api-Key": "plugin-key"}, json={}).status_code == 401
    assert credential_client.post(URL, headers=HEADERS, json={}).status_code == 422
    response = credential_client.post(URL, headers=HEADERS, json={"tenant_id": "workspace"})
    assert response.get_json() == {"credentials": []}
